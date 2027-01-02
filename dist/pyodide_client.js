/**
 * SwtorSim Client-Side Pyodide Bridge & Multi-Core Web Worker Pool
 *
 * Automatically detects whether the simulator is running against a local Python
 * HTTP server (web_gui.py) or running standalone in the browser via Pyodide WebAssembly.
 *
 * In WebAssembly mode:
 * - Automatically detects CPU cores via navigator.hardwareConcurrency.
 * - Spins up a pool of Pyodide Web Workers executing across multiple CPU cores in parallel.
 * - Transparently intercepts '/api/*' requests, queues them until Worker 0 is ready,
 *   and divides Monte Carlo batches across workers.
 */

/* global Worker, Response, navigator */

(function () {
  "use strict";

  if (window.location.protocol === "file:") {
    console.warn("[SwtorSim] Running via file:// protocol. Web Workers and fetch may be blocked by browser CORS policy.");
  }

  const urlParams = new URLSearchParams(window.location.search);
  const forcedBackend = urlParams.get("backend");

  let isNativeServer = false;
  if (forcedBackend === "wasm") {
    isNativeServer = false;
  } else if (forcedBackend === "native") {
    isNativeServer = true;
  } else if (
    (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1") &&
    window.location.port !== "" &&
    window.location.port !== "8080"
  ) {
    isNativeServer = true;
  }

  // Pages can ask which engine answers their /api calls ("native" server or "wasm" in the browser).
  window.__swtorsimBackend = isNativeServer ? "native" : "wasm";
  // The debugger starts only one worker at first; the others start when a measurement needs them.
  const isDebuggerPage = window.location.pathname.includes("debugger");

  const isBuilderPage = window.location.pathname.includes("rotation_builder") || (typeof document !== "undefined" && document.title && document.title.includes("Rotation Builder"));

  // Determine concurrency:
  // Rotation Builder uses 1 dedicated worker for instant catalog/loadout discovery and fast 30s preview.
  // Mobile / low-memory devices default to 1 worker to prevent browser tab OOM crashes from multiple WASM heaps.
  // Desktop Combat Simulator uses multi-core worker pool for parallel Monte Carlo simulations.
  const hardwareCores = typeof navigator !== "undefined" && navigator.hardwareConcurrency ? navigator.hardwareConcurrency : 4;
  const isMobileDevice = typeof navigator !== "undefined" && (
    /Android|iPhone|iPad|iPod|Mobile|Opera Mini|IEMobile/i.test(navigator.userAgent || "") ||
    (typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(max-width: 900px) and (pointer: coarse)").matches) ||
    (typeof navigator.deviceMemory === "number" && navigator.deviceMemory <= 4)
  );
  window.__swtorsimIsMobile = isMobileDevice;

  let savedCores = null;
  try {
    const raw = localStorage.getItem("swtor_wasm_cores");
    if (raw) savedCores = parseInt(raw, 10);
  } catch (_e) {}

  const autoDefaultCores = isMobileDevice ? 1 : hardwareCores;
  const hasSavedCores = Boolean(savedCores && savedCores >= 1 && savedCores <= hardwareCores);
  const defaultCores = hasSavedCores ? savedCores : autoDefaultCores;
  // The debugger replays one fight many times but starts workers only when asked: default to a modest pool.
  const targetPoolSize = isBuilderPage ? 1 : (isDebuggerPage && !hasSavedCores ? Math.min(isMobileDevice ? 1 : 6, hardwareCores) : Math.max(1, defaultCores));

  let resolveReady, rejectReady;
  const readyPromise = new Promise((resolve, reject) => {
    resolveReady = resolve;
    rejectReady = reject;
  });

  // Names the cloud accepts (functions/_lib/security.js :: CUSTOM_FILE_KEY_RE): one other name and it refuses all files.
  const MAX_STEM_LENGTH = 100;
  const UNNAMED = { rotations: "Rotation 1", run_config: "Config 1", builds: "Build 1", choices: "Choices 1" };

  // Accented letters become plain ones, other characters the cloud does not accept are left out.
  function cleanName(name, maxLength) {
    if (/^[a-zA-Z0-9 _\-.]+$/.test(name) && !name.includes("..") && name.length <= maxLength) return name;
    const clean = name.normalize("NFKD").replace(/[^a-zA-Z0-9 _\-.]+/g, "").replace(/\.{2,}/g, ".").replace(/ {2,}/g, " ");
    const short = clean.slice(0, maxLength).trim();
    return /[a-zA-Z0-9]/.test(short) ? short : "";
  }

  // The name (without folders) a file gets here. category: a key of UNNAMED.
  function cleanFileName(name, category) {
    const stem = String(name).replace(/^.*[\\/]/, "").trim().replace(/\.json$/i, "");
    return `${cleanName(stem, MAX_STEM_LENGTH) || UNNAMED[category] || "File 1"}.json`;
  }

  // The same for a whole path (data/<category>/custom/...).
  function cleanPath(path) {
    const parts = path.split("/");
    const name = cleanFileName(parts.pop(), parts[1]?.toLowerCase());
    return [...parts.map((folder) => cleanName(folder, 40)).filter(Boolean), name].join("/");
  }

  // Files of leaderboard builds opened with "Load & Verify" (dps_leaderboard_ui.html); the group is the entry's tag.
  // They stay in this browser, only the last few are kept, and the pages never save under these names (ownFileName).
  const OPENED_BUILD_RE = /^data\/(?:(?:run_config|builds)\/custom\/lb_[a-z0-9_]+|rotations\/custom\/[^/]+\/[^/]+\/lb)_([0-9a-f]{8})\.json$/;
  const OPENED_BUILDS_KEPT = 5;

  // The paths of such files, without those that one of the user's own run configs needs.
  function openedBuildPaths(files) {
    const paths = Object.keys(files).filter((path) => OPENED_BUILD_RE.test(path));
    if (!paths.length) return paths;
    const configs = Object.keys(files).filter((path) => path.startsWith("data/run_config/") && !OPENED_BUILD_RE.test(path));
    return paths.filter((path) => !configs.some((config) => String(files[config]).includes(path)));
  }

  // The user's files without the opened leaderboard builds: what belongs to the account and goes to the cloud.
  function ownFiles(files) {
    const opened = new Set(openedBuildPaths(files));
    return Object.fromEntries(Object.entries(files).filter(([path]) => !opened.has(path)));
  }

  // The name a page's save or import gets: never that of an opened leaderboard build.
  function ownFileName(name, category) {
    return cleanFileName(name, category).replace(/^lb_(?=(?:[a-z0-9_]+_)?[0-9a-f]{8}\.json$)/, "leaderboard_");
  }

  // [old name, new name] of files renamed since the user was last told (see reportRenamed).
  const renamedFiles = [];

  function loadCustomFilesFromStorage() {
    try {
      const raw = localStorage.getItem("swtor_custom_files");
      if (!raw) return {};
      const files = JSON.parse(raw);
      const sanitized = {};
      let changed = false;
      // Everything stored here is user-made, so it belongs under a custom folder. Rotations saved
      // before the pre-set / custom split (data/rotations/<class>/<spec>/) move to data/rotations/custom/.
      const moved = {};
      const renames = [];
      for (const [k, content] of Object.entries(files)) {
        if (!k.includes("/custom/")) {
          let newKey = k;
          if (k.startsWith("data/Choices/") || k.startsWith("data/choices/")) {
            newKey = k.replace(/^data\/[Cc]hoices\//, "data/Choices/custom/");
          } else if (k.startsWith("data/builds/")) {
            newKey = k.replace("data/builds/", "data/builds/custom/");
          } else if (k.startsWith("data/run_config/")) {
            newKey = k.replace("data/run_config/", "data/run_config/custom/");
          } else if (k.startsWith("data/rotations/")) {
            newKey = k.replace("data/rotations/", "data/rotations/custom/");
            if (!files[newKey]) moved[k] = newKey;
          }
          if (newKey !== k) changed = true;
          if (newKey === k || !files[newKey]) {
            sanitized[newKey] = content;
          }
        } else {
          sanitized[k] = content;
        }
      }
      // Names the cloud refuses. A file whose new name is taken by a different one gets a number.
      for (const [path, content] of Object.entries(sanitized)) {
        const clean = cleanPath(path);
        if (clean === path) continue;
        const free = sanitized[clean] === undefined || sanitized[clean] === content ? clean : numberedPath(clean, content, sanitized);
        delete sanitized[path];
        sanitized[free] = content;
        for (const old of Object.keys(moved)) if (moved[old] === path) moved[old] = free;
        moved[path] = free;
        renames.push([baseName(path), baseName(free)]);
        changed = true;
      }
      // Saved run configs that pointed at a moved file follow it.
      if (Object.keys(moved).length > 0) {
        for (const [k, content] of Object.entries(sanitized)) {
          if (!k.startsWith("data/run_config/")) continue;
          try {
            const rc = JSON.parse(content);
            let followed = false;
            for (const field of ["rotation_path", "stats_path"]) {
              const target = rc && typeof rc[field] === "string" ? moved[rc[field].replace(/\\/g, "/")] : null;
              if (!target) continue;
              rc[field] = target;
              followed = true;
            }
            if (followed) sanitized[k] = JSON.stringify(rc, null, 2);
          } catch (_e) {}
        }
      }
      const opened = openedBuildPaths(sanitized);
      const tag = (path) => OPENED_BUILD_RE.exec(path)[1];
      const kept = [...new Set(opened.map(tag).reverse())].slice(0, OPENED_BUILDS_KEPT); // the last opened come last
      for (const path of opened) {
        if (kept.includes(tag(path))) continue;
        delete sanitized[path];
        changed = true;
      }
      if (changed) {
        try {
          localStorage.setItem("swtor_custom_files", JSON.stringify(sanitized));
          renamedFiles.push(...renames);
          if (renames.length) setTimeout(reportRenamed, 0);
        } catch (_e) {} // no room: done again on the next load
      }
      return sanitized;
    } catch (_e) {
      return {};
    }
  }

  // The stored files as this tab last saw or wrote them (see noticeOtherTabs).
  let lastStorageSnapshot = "";
  // The browser's storage could not take the files: this tab works from memory (the cloud still gets them).
  let storageFull = false;
  // The kind of notice the user closed (see updateNotice).
  let hiddenNotice = "";

  function storageSnapshot() {
    try {
      return localStorage.getItem("swtor_custom_files") || "{}";
    } catch (_e) {
      return "{}";
    }
  }

  // The files as they are now. Other tabs and the leaderboard page write them too, so this can be newer than state.
  function currentFiles() {
    const stored = loadCustomFilesFromStorage();
    return storageFull ? { ...stored, ...state.customFiles } : stored;
  }

  function saveCustomFilesToStorage(filesMap) {
    state.customFiles = filesMap;
    try {
      const raw = JSON.stringify(filesMap);
      localStorage.setItem("swtor_custom_files", raw);
      lastStorageSnapshot = raw;
      storageFull = false;
    } catch (_e) {
      storageFull = true;
      hiddenNotice = "";
      // Deletions are stored all the same, so that they can make room.
      const stored = loadCustomFilesFromStorage();
      const left = Object.entries(stored).filter(([path]) => filesMap[path] !== undefined);
      if (left.length < Object.keys(stored).length) {
        try {
          localStorage.setItem("swtor_custom_files", JSON.stringify(Object.fromEntries(left)));
          lastStorageSnapshot = storageSnapshot();
        } catch (_e2) {}
      }
    }
    updateNotice();
  }

  const state = {
    mode: isNativeServer ? "native" : "pyodide",
    targetPoolSize: targetPoolSize,
    workers: [],
    isReady: isNativeServer,
    readyPromise: isNativeServer ? Promise.resolve() : readyPromise,
    customFiles: loadCustomFilesFromStorage(),
    sharedFiles: {}, // path -> content of the presets that Axiom members changed for everyone
    latestProgress: { running: false, mode: "TEST", completed: 0, total: 1, pct: 0.0 },
    cancelRequested: false
  };

  // --- UI Helpers ---

  function updateBackendBadge(label, className) {
    let badge = document.getElementById("swtor-backend-badge");
    if (!badge) {
      const headerControls = document.querySelector(".header-controls") || document.querySelector("header");
      if (headerControls) {
        badge = document.createElement("div");
        badge.id = "swtor-backend-badge";
        badge.style.fontSize = "11px";
        badge.style.fontWeight = "600";
        badge.style.padding = "2px 7px";
        badge.style.borderRadius = "4px";
        badge.style.border = "1px solid var(--border)";
        badge.style.letterSpacing = "0.2px";
        badge.style.display = "inline-flex";
        badge.style.alignItems = "center";
        badge.style.gap = "5px";
        badge.style.cursor = "default";
        badge.style.userSelect = "none";
        headerControls.prepend(badge);
      }
    }
    if (badge) {
      const readyCount = state.workers ? state.workers.filter(w => w.isReady).length : 0;
      const isWarming = label && label.includes("Warming");

      const dotStyle = (color) => `display:inline-block; width:6px; height:6px; border-radius:50%; background:${color}; flex-shrink:0;`;

      if (className === "badge-native" || state.mode === "native") {
        badge.style.background = "var(--green-bg)";
        badge.style.color = "var(--green)";
        badge.style.borderColor = "var(--green)";
        badge.title = "Running on Native CPython with OS multiprocessing.Pool";
        badge.innerHTML = `<span style="${dotStyle('var(--green)')}"></span><span>Native</span>`;
      } else if (isWarming) {
        badge.style.background = "var(--amber-bg)";
        badge.style.color = "var(--amber)";
        badge.style.borderColor = "var(--amber)";
        badge.title = isBuilderPage
          ? "Warming Web Worker environment..."
          : `Warming Web Workers (${readyCount}/${state.targetPoolSize} cores online)...`;
        // The count is in the title (and on the Run button), so the badge keeps one short width while cores start.
        badge.innerHTML = `<span style="${dotStyle('var(--amber)')}"></span><span>Warming</span>`;
      } else {
        badge.style.background = "var(--accent-bg)";
        badge.style.color = "var(--accent)";
        badge.style.borderColor = "var(--accent)";
        badge.title = isBuilderPage
          ? "Running In-Browser via Pyodide WebAssembly"
          : `Running In-Browser via Pyodide WebAssembly (${readyCount}/${state.targetPoolSize} cores online)`;
        badge.innerHTML = `<span style="${dotStyle('var(--accent)')}"></span><span>Web</span>`;
      }
      if (state.mode === "pyodide" && !isBuilderPage) {
        updateCoreSelectorUI();
      }
    }
  }

  function updateCoreSelectorUI() {
    if (state.mode !== "pyodide" || isBuilderPage) {
      const existing = document.getElementById("swtor-core-selector-container");
      if (existing) existing.remove();
      return;
    }
    let container = document.getElementById("swtor-core-selector-container");
    if (!container) {
      const headerControls = document.querySelector(".header-controls") || document.querySelector("header");
      if (headerControls) {
        container = document.createElement("div");
        container.id = "swtor-core-selector-container";
        container.style.display = "inline-flex";
        container.style.alignItems = "center";
        container.style.gap = "4px";
        container.style.marginLeft = "4px";

        const label = document.createElement("label");
        label.htmlFor = "swtor-core-select";
        label.textContent = "Cores:";
        label.style.fontSize = "11px";
        label.style.color = "#ffffff";
        label.style.fontWeight = "600";

        const select = document.createElement("select");
        select.id = "swtor-core-select";
        select.style.fontSize = "11px";
        select.style.padding = "2px 6px";
        select.style.background = "var(--bg-input)";
        select.style.color = "var(--text-main)";
        select.style.border = "1px solid var(--border)";
        select.style.borderRadius = "4px";
        select.style.cursor = "pointer";

        // Generate core choices based on detected hardware concurrency
        const coreOptions = [];
        if (hardwareCores > 1) coreOptions.push(1);
        [2, 4, 8, 12, 16, 24, 32].forEach(n => {
          if (hardwareCores >= n && !coreOptions.includes(n)) coreOptions.push(n);
        });
        if (!coreOptions.includes(hardwareCores)) coreOptions.push(hardwareCores);
        coreOptions.sort((a, b) => a - b);

        coreOptions.forEach(optVal => {
          const opt = document.createElement("option");
          opt.value = optVal;
          if (optVal === hardwareCores) {
            opt.textContent = `${optVal} (Max)`;
          } else {
            opt.textContent = `${optVal}`;
          }
          select.appendChild(opt);
        });

        select.value = state.targetPoolSize;
        select.addEventListener("change", (e) => {
          const chosen = parseInt(e.target.value, 10);
          if (chosen && chosen > 0) {
            setTargetPoolSize(chosen);
          }
        });

        container.appendChild(label);
        container.appendChild(select);

        const badge = document.getElementById("swtor-backend-badge");
        if (badge && badge.parentNode) {
          badge.parentNode.insertBefore(container, badge.nextSibling);
        } else {
          headerControls.prepend(container);
        }
      }
    } else {
      const select = document.getElementById("swtor-core-select");
      if (select && parseInt(select.value, 10) !== state.targetPoolSize) {
        select.value = state.targetPoolSize;
      }
    }
  }

  function setTargetPoolSize(newSize) {
    newSize = Math.max(1, Math.min(newSize, hardwareCores));
    state.targetPoolSize = newSize;
    try {
      localStorage.setItem("swtor_wasm_cores", String(newSize));
    } catch (_e) {}

    // Trim workers beyond newSize to instantly release browser memory
    while (state.workers.length > newSize) {
      const w = state.workers.pop();
      try {
        w.worker.terminate();
        console.log(`[SwtorSim] Terminated worker #${w.index} to free RAM.`);
      } catch (_e) {}
    }

    // Expand workers if secondary workers have been initialized
    if (secondaryWorkersStarted && state.workers.length < newSize) {
      for (let i = state.workers.length; i < newSize; i++) {
        const secWorker = createWorkerInstance(i);
        state.workers.push(secWorker);
      }
    }

    const readyCount = state.workers.filter(w => w.isReady).length;
    updateBackendBadge(`Pyodide [WASM Multi-Core: ${readyCount}/${state.targetPoolSize} Cores]`, "badge-wasm");
  }

  function showLoadingOverlay(initialText) {
    let overlay = document.getElementById("swtor-loading-overlay");
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.id = "swtor-loading-overlay";
      overlay.style.position = "fixed";
      overlay.style.top = "0";
      overlay.style.left = "0";
      overlay.style.width = "100vw";
      overlay.style.height = "100vh";
      overlay.style.backgroundColor = "rgba(88, 171, 223, 0.85)";
      overlay.style.backdropFilter = "blur(4px)";
      overlay.style.zIndex = "99999";
      overlay.style.display = "flex";
      overlay.style.flexDirection = "column";
      overlay.style.alignItems = "center";
      overlay.style.justifyContent = "center";
      overlay.style.color = "#0c2138";
      overlay.style.fontFamily = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";

      overlay.innerHTML = `
        <div style="background:var(--bg-card); border:1px solid var(--border); border-radius:8px; padding:28px 36px; text-align:center; max-width:440px; box-shadow:0 12px 32px rgba(12,33,56,0.25);">
          <div style="font-size:16px; font-weight:700; margin-bottom:12px; color:var(--accent); display:flex; align-items:center; justify-content:center; gap:8px;">
            <span>SwtorSim WebAssembly</span>
          </div>
          <div id="swtor-loading-text" style="font-size:13px; color:var(--text-muted); margin-bottom:18px;">${initialText}</div>
          <div style="width:100%; height:4px; background:var(--bg-base); border-radius:2px; overflow:hidden;">
            <div id="swtor-loading-progress" style="width:100%; height:100%; background:linear-gradient(90deg, #58abdf, #ff7818); animation:pulseBar 1.5s infinite linear;"></div>
          </div>
        </div>
      `;
      if (document.body) {
        document.body.appendChild(overlay);
      } else {
        window.addEventListener("DOMContentLoaded", () => document.body.appendChild(overlay));
      }
    }
  }

  function updateLoadingOverlay(text) {
    const el = document.getElementById("swtor-loading-text");
    if (el) el.textContent = text;
  }

  function hideLoadingOverlay() {
    const overlay = document.getElementById("swtor-loading-overlay");
    if (overlay) overlay.remove();
  }

  // --- Worker Lifecycle & Pool Manager ---

  function createWorkerInstance(index) {
    let resolveWorkerReady, rejectWorkerReady;
    const workerReadyPromise = new Promise((res, rej) => {
      resolveWorkerReady = res;
      rejectWorkerReady = rej;
    });

    workerReadyPromise.catch(() => {}); // a cancelled/terminated worker settles this; avoid unhandled-rejection noise

    const wState = {
      index,
      worker: new Worker("sim_worker.js", { type: "module" }),
      isReady: false,
      readyPromise: workerReadyPromise,
      rejectReady: rejectWorkerReady,
      pendingRequests: new Map(),
      requestId: 0,
      completedRuns: 0,
      sentFiles: null // path -> content of the user's files this worker has, once it is up
    };

    wState.worker.onmessage = function (event) {
      const data = event.data || {};

      if (data.type === "STATUS") {
        if (index === 0) updateLoadingOverlay(data.text);
        return;
      }

      if (data.type === "PROGRESS") {
        wState.completedRuns = Number(data.completed) || 0;
        updateAggregatedProgress();
        return;
      }

      if (data.type === "READY") {
        wState.sentFiles = new Map();
        sharedPresetsSettled.then(() => syncCustomFilesToWorker(wState)).catch(err => {
          console.error(`Error syncing custom files to worker #${index}:`, err);
        }).finally(() => {
          wState.isReady = true;
          resolveWorkerReady();

          const readyCount = state.workers.filter(w => w.isReady).length;
          if (index === 0) {
            state.isReady = true;
            hideLoadingOverlay();
            console.log(`[SwtorSim] Primary Pyodide Worker is ready.`);
            if (resolveReady) resolveReady();
            // Spawn secondary workers in background
            initSecondaryWorkers();
          } else {
            console.log(`[SwtorSim] Secondary Pyodide Worker #${index} ready (${readyCount}/${state.targetPoolSize} cores online).`);
          }
          updateBackendBadge(`Pyodide [WASM Multi-Core: ${readyCount}/${state.targetPoolSize} Cores]`, "badge-wasm");
        });
        return;
      }

      if (data.type === "ERROR") {
        console.error(`[SwtorSim Worker #${index} Error]`, data.error);
        if (index === 0) {
          hideLoadingOverlay();
          alert("Simulation Engine Initialization Error:\n" + data.error);
          if (rejectReady) rejectReady(new Error(data.error));
        }
        rejectWorkerReady(new Error(data.error));
        return;
      }

      if (data.id !== undefined && wState.pendingRequests.has(data.id)) {
        const { resolve, reject } = wState.pendingRequests.get(data.id);
        wState.pendingRequests.delete(data.id);
        if (data.error) {
          reject(new Error(data.error));
        } else {
          resolve(data.result);
        }
      }
    };

    wState.worker.onerror = function (err) {
      console.error(`[SwtorSim Worker #${index} Failure]`, err);
      if (index === 0 && rejectReady) rejectReady(err);
      rejectWorkerReady(err);
    };

    wState.worker.postMessage({ action: "INIT", assetsUrl: "swtorsim_assets.zip?v=1798906926" });
    return wState;
  }

  let secondaryWorkersStarted = false;
  function initSecondaryWorkers() {
    if (isBuilderPage || isDebuggerPage || state.targetPoolSize <= 1) return;
    if (secondaryWorkersStarted) return;
    secondaryWorkersStarted = true;
    for (let i = 1; i < state.targetPoolSize; i++) {
      const secWorker = createWorkerInstance(i);
      state.workers.push(secWorker);
    }
  }

  async function ensureAllWorkersReady() {
    await state.readyPromise;
    if (state.targetPoolSize <= 1) return;
    if (!secondaryWorkersStarted) {
      initSecondaryWorkers();
    }
    // Ensure all workers up to targetPoolSize are created
    while (state.workers.length < state.targetPoolSize) {
      const secWorker = createWorkerInstance(state.workers.length);
      state.workers.push(secWorker);
    }

    const activeWorkers = state.workers.slice(0, state.targetPoolSize);
    const pending = activeWorkers.filter(w => !w.isReady);
    if (pending.length > 0) {
      const runBtn = document.getElementById("runSimBtn");
      const updateWarmingStatus = () => {
        const readyCount = activeWorkers.filter(w => w.isReady).length;
        if (runBtn) runBtn.textContent = `⏳ Warming ${readyCount}/${state.targetPoolSize}`; // short: fits the Run button's fixed width
        updateBackendBadge(`Pyodide [Warming Cores: ${readyCount}/${state.targetPoolSize}]`, "badge-wasm");
      };
      updateWarmingStatus();
      await Promise.all(activeWorkers.map(w => w.readyPromise.then(() => {
        updateWarmingStatus();
      })));
    }
    const readyCount = activeWorkers.filter(w => w.isReady).length;
    updateBackendBadge(`Pyodide [WASM Multi-Core: ${readyCount}/${state.targetPoolSize} Cores]`, "badge-wasm");
  }

  function updateAggregatedProgress() {
    const totalRuns = state.latestProgress.total || 1;
    let completedRuns = 0;
    const activeWorkers = state.workers.slice(0, state.targetPoolSize);
    activeWorkers.forEach(w => {
      completedRuns += (w.completedRuns || 0);
    });
    const safeCompleted = Math.min(totalRuns, completedRuns);
    const pct = Math.round((safeCompleted / totalRuns) * 100.0 * 10) / 10;
    state.latestProgress.completed = safeCompleted;
    state.latestProgress.pct = pct;
  }

  // Resolves once the shared presets are here. The simulator does not wait long for them: without them it starts with
  // the built-in ones, and takes them over when they do arrive.
  let sharedPresetsSettled = Promise.resolve();

  // Gets the presets that Axiom members changed (functions/api/presets.js). Any failure leaves things as they are.
  async function loadSharedPresets() {
    try {
      const res = await originalFetch("/api/presets");
      if (!res.ok) return;
      const { files } = await res.json();
      if (!files || typeof files !== "object" || JSON.stringify(files) === JSON.stringify(state.sharedFiles)) return;
      state.sharedFiles = files;
      if (state.workers.some((w) => w.sentFiles)) await publishFiles();
    } catch (_e) {} // no server functions (a plain static copy of the site), or offline
  }

  // Tells a worker what changed in the shared presets and in the user's files since it was last told. The messages go out at once and in order,
  // so a call that overlaps another one cannot leave an older version behind.
  async function syncCustomFilesToWorker(wState) {
    const files = { ...state.sharedFiles, ...state.customFiles };
    const sent = wState.sentFiles;
    const changed = [...new Set([...sent.keys(), ...Object.keys(files)])].filter((vPath) => sent.get(vPath) !== files[vPath]);
    await Promise.all(changed.map((vPath) => {
      const content = files[vPath];
      if (content === undefined) sent.delete(vPath);
      else sent.set(vPath, content);
      const call = content === undefined
        ? callSpecificWorker(wState, "DELETE_VIRTUAL_FILE", { path: vPath })
        : callSpecificWorker(wState, "WRITE_VIRTUAL_FILE", { path: vPath, content });
      return call.catch((err) => {
        console.error(`Failed to sync custom file ${vPath} to worker #${wState.index}:`, err);
        sent.delete(vPath); // sent again next time
      });
    }));
  }

  // Workers that are still starting get all files once they are up (see READY).
  async function syncWorkers() {
    await Promise.all(state.workers.filter((w) => w.sentFiles).map(syncCustomFilesToWorker));
  }

  // The version of each file this page last showed or wrote. A save replaces that version, never one it did not show.
  const shownFiles = { ...state.customFiles };

  function noteShown(files, path) {
    if (files[path] !== undefined) shownFiles[path] = files[path];
  }

  // A free name for another version of a file, or the name of a copy that already holds that version.
  function copyPath(path, content, ...maps) {
    for (let n = 1; ; n++) {
      const copy = path.replace(/(\.json)?$/, `_cloud${n > 1 ? `_${n}` : ""}.json`);
      if (maps.every((files) => files[copy] === undefined || files[copy] === content)) return copy;
    }
  }

  function jsonAnswer(body, status = 200) {
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }

  function baseName(path) {
    return path.split("/").pop();
  }

  // The name for a page's save. Saving your own file again replaces it; when the name had to be changed, the file that
  // has the new one may be another, so the user is asked.
  function saveName(payload, fallback, category) {
    const asked = String(payload.filename || fallback).trim().replace(/^.*[\\/]/, "").replace(/(\.json)?$/, ".json");
    const filename = ownFileName(asked, category);
    return { filename, onConflict: payload.on_conflict || (filename === asked ? "replace" : "ask") };
  }

  // path with the first free number, or the name of a numbered copy that already holds this content.
  function numberedPath(path, content, ...maps) {
    for (let n = 2; ; n++) {
      const free = path.replace(/(\.json)?$/, `_${n}.json`);
      if (maps.every((files) => files[free] === undefined || files[free] === content)) return free;
    }
  }

  // Where to save a file when a different one may have its name (same rules as data_access.py :: place_file):
  // { path }, or { question } to answer with when the user has to be asked first.
  function placeFile(path, content, onConflict) {
    const files = currentFiles();
    if (onConflict === "replace" || files[path] === undefined || files[path] === content) return { path };
    const free = numberedPath(path, content, files);
    if (onConflict === "keep") return { path: free };
    const filename = baseName(path);
    return { question: jsonAnswer({ exists: true, error: `You already have a file named ${filename}.`, filename, free_filename: baseName(free) }, 409) };
  }

  function reportRenamed() {
    const names = renamedFiles.splice(0);
    if (!names.length) return;
    const lines = names.slice(0, 10).map(([old, name]) => `${old} is now ${name}`);
    if (names.length > lines.length) lines.push(`... and ${names.length - lines.length} more`);
    window.alert(`Some of your files had characters in their names that stop cloud saves from working, so they were renamed:\n\n${lines.join("\n")}`);
  }

  function reportCopies(copies) {
    const lines = copies.slice(0, 10).map(([path, copy]) => `${baseName(path)}: the other version is now ${baseName(copy)}`);
    if (copies.length > lines.length) lines.push(`... and ${copies.length - lines.length} more`);
    window.alert(`Changed here and in another tab or on another device. Both versions were kept:\n\n${lines.join("\n")}`);
  }

  // Saves one file (content null: deletes it), here and later in the cloud.
  async function storeCustomFile(vPath, content) {
    const otherTabsWrote = storageSnapshot() !== lastStorageSnapshot;
    const files = currentFiles();
    const existing = files[vPath];
    const copies = [];
    if (content === null) {
      noteDeleted(vPath);
      delete files[vPath];
    } else {
      if (existing !== undefined && existing !== content && existing !== shownFiles[vPath]) {
        copies.push([vPath, copyPath(vPath, existing, files)]);
        files[copies[0][1]] = existing;
      }
      files[vPath] = content;
      shownFiles[vPath] = content;
    }
    saveCustomFilesToStorage(files);
    scheduleSync();
    if (otherTabsWrote || copies.length) await publishFiles();
    else await syncWorkers();
    if (copies.length) reportCopies(copies);
  }

  // Gives the current files to the workers and lets the page refresh its lists.
  async function publishFiles() {
    await syncWorkers();
    if (typeof window.onSwtorCustomFilesChanged === "function") window.onSwtorCustomFilesChanged();
  }

  async function replaceFiles(files) {
    saveCustomFilesToStorage(files);
    await publishFiles();
  }

  async function noticeOtherTabs() {
    if (storageSnapshot() === lastStorageSnapshot) return;
    state.customFiles = currentFiles();
    lastStorageSnapshot = storageSnapshot();
    await publishFiles();
  }

  function callSpecificWorker(wState, action, payload) {
    return new Promise((resolve, reject) => {
      const id = ++wState.requestId;
      wState.pendingRequests.set(id, { resolve, reject });
      wState.worker.postMessage({ id, action, payload });
    });
  }

  async function callPrimaryWorker(action, payload) {
    await state.readyPromise;
    return await callSpecificWorker(state.workers[0], action, payload);
  }

  // --- Cancellation ---

  // Workers run synchronous Python and cannot be interrupted cooperatively, so cancelling terminates
  // every worker and boots a fresh primary (secondary cores re-spawn once it is ready).
  function cancelActiveSimulation() {
    state.cancelRequested = true;
    const cancelErr = new Error("Simulation cancelled");
    const old = state.workers;
    state.workers = [];
    old.forEach(w => {
      try { w.worker.terminate(); } catch (_e) {}
      w.pendingRequests.forEach(({ reject }) => reject(cancelErr));
      w.pendingRequests.clear();
      if (!w.isReady && w.rejectReady) w.rejectReady(cancelErr);
    });
    state.latestProgress.running = false;
    state.isReady = false;
    state.readyPromise = new Promise((resolve, reject) => {
      resolveReady = resolve;
      rejectReady = reject;
    });
    secondaryWorkersStarted = false;
    updateBackendBadge("Pyodide [Warming Cores: 0/" + state.targetPoolSize + "]", "badge-wasm");
    state.workers.push(createWorkerInstance(0));
  }

  // --- Multi-Core Parallel Batch Dispatcher ---

  async function executeBatchMultiCore(payload) {
    await state.readyPromise;

    // Gate: guarantee 100% of the worker pool is warm and ready before running
    await ensureAllWorkersReady();

    const totalIterations = Math.max(1, Math.min(10000, parseInt(payload.iterations, 10) || 50));

    // Get active pool workers up to chosen targetPoolSize
    const activeWorkers = state.workers.slice(0, state.targetPoolSize).filter(w => w.isReady);
    const numWorkers = Math.min(activeWorkers.length, totalIterations);

    // If only 1 worker ready, execute sequentially on Worker 0
    if (numWorkers <= 1) {
      return await callSpecificWorker(state.workers[0], "SIMULATE", payload);
    }

    // Reset progress tracking counters across active workers
    activeWorkers.forEach(w => { w.completedRuns = 0; });
    state.latestProgress = {
      running: true,
      mode: "BATCH",
      completed: 0,
      total: totalIterations,
      pct: 0.0
    };

    // Divide iterations evenly across ready hardware workers
    const baseCount = Math.floor(totalIterations / numWorkers);
    const remainder = totalIterations % numWorkers;
    let currentStartId = 0;

    const t0 = performance.now();
    const slicePromises = [];

    for (let i = 0; i < numWorkers; i++) {
      const sliceCount = baseCount + (i < remainder ? 1 : 0);
      const workerState = activeWorkers[i];
      const slicePayload = {
        ...payload,
        start_run_id: currentStartId,
        slice_count: sliceCount
      };
      currentStartId += sliceCount;

      slicePromises.push(callSpecificWorker(workerState, "SIMULATE_SLICE", slicePayload));
    }

    // Execute slices simultaneously across multiple CPU cores
    const sliceResults = await Promise.all(slicePromises);
    const wallMs = Math.round(performance.now() - t0);

    // Merge all harvested runs from all worker threads
    const allHarvested = [];
    for (const res of sliceResults) {
      if (res && res.error) {
        throw new Error(res.error);
      }
      if (Array.isArray(res.harvested)) {
        allHarvested.push(...res.harvested);
      }
    }

    // Hand the complete harvested dataset to Worker 0 to compute final report & breakdowns
    const finalReport = await callSpecificWorker(state.workers[0], "AGGREGATE_BATCH", {
      payload: payload,
      all_harvested: allHarvested,
      wall_ms: wallMs,
      total_iterations: totalIterations
    });

    state.latestProgress.running = false;
    return finalReport;
  }

  // --- Debugger (debugger.html): single-run actions go to one worker, measuring is split across the pool ---

  const DEBUG_SINGLE_ROUTES = {
    "/api/configs": "DEBUG_CONFIGS",
    "/api/trace": "DEBUG_TRACE",
    "/api/state": "DEBUG_STATE",
    "/api/change": "DEBUG_CHANGE"
  };

  function debugProgress(label, done, total) {
    window.dispatchEvent(new CustomEvent("swtor-debug-progress", { detail: { label, done, total } }));
  }

  // The workers a measurement runs on; starts the missing ones and waits for them (reporting how many are ready).
  async function activeDebugWorkers() {
    await state.readyPromise;
    while (state.workers.length < state.targetPoolSize) {
      state.workers.push(createWorkerInstance(state.workers.length));
    }
    const pool = state.workers.slice(0, state.targetPoolSize);
    const readyCount = () => pool.filter(w => w.isReady).length;
    if (readyCount() < pool.length) {
      debugProgress("Starting workers", readyCount(), pool.length);
      await Promise.all(pool.map(w => w.readyPromise.then(() => debugProgress("Starting workers", readyCount(), pool.length))));
    }
    return pool.filter(w => w.isReady);
  }

  // Splits ``count`` consecutive items starting at ``first`` over ``parts`` workers (empty parts dropped).
  function splitRange(first, count, parts) {
    const base = Math.floor(count / parts), extra = count % parts, out = [];
    let at = first;
    for (let i = 0; i < parts; i++) {
      const n = base + (i < extra ? 1 : 0);
      if (n > 0) out.push({ first: at, count: n });
      at += n;
    }
    return out;
  }

  // The fields that name the fight (a saved config or the simulator's setup), passed on to every slice.
  function debugFight(p) {
    return { config: p.config, setup: p.setup, environment: p.environment, seed: p.seed, duration: p.duration, dummy_hp: p.dummy_hp };
  }

  function checked(result) {
    if (result && result.error) throw new Error(result.error);
    return result;
  }

  async function debugMeasure(p) {
    const workers = await activeDebugWorkers();
    const cap = Math.max(1, Math.min(5000, parseInt(p.trials, 10) || 500));
    const window_ = Math.max(0, Number(p.window) || 0), started = performance.now(), trials = [];
    const batch = Math.max(16, workers.length * 4);
    for (;;) {
      const count = Math.min(batch, cap - trials.length);
      if (count > 0) {
        const parts = splitRange(trials.length, count, workers.length);
        const slices = await Promise.all(parts.map((part, i) => callSpecificWorker(workers[i], "DEBUG_TRIALS", {
          ...debugFight(p), key: p.key, anchor: p.anchor, window: window_, first: part.first, count: part.count
        })));
        for (const slice of slices) trials.push(...checked(slice));
      }
      // The stop rule is applied in trial order by one worker, so the result equals the serial run.
      const agg = checked(await callSpecificWorker(workers[0], "DEBUG_MEASURE_AGG", {
        key: p.key, anchor: p.anchor, window: window_, trials, max_trials: cap, source: p.source || "",
        seconds: (performance.now() - started) / 1000
      }));
      debugProgress("Replaying", trials.length, cap);
      if (agg.done) return agg.result;
      if (count <= 0) throw new Error("The measurement needs more trials than the cap allows.");
    }
  }

  async function debugSweep(p) {
    const workers = await activeDebugWorkers(), started = performance.now();
    const fight = debugFight(p), step = Number(p.step) || 1;
    const plan = checked(await callSpecificWorker(workers[0], "DEBUG_SWEEP_PLAN", { ...fight, key: p.key, anchor: p.anchor, step }));
    debugProgress("Replaying", 1, plan.values.length + 1);
    const parts = splitRange(0, plan.values.length, workers.length);
    const slices = await Promise.all(parts.map((part, i) => callSpecificWorker(workers[i], "DEBUG_FORCED", {
      ...fight, key: p.key, anchor: p.anchor, values: plan.values.slice(part.first, part.first + part.count)
    })));
    const results = [];
    for (const slice of slices) results.push(...checked(slice));
    debugProgress("Replaying", plan.values.length + 1, plan.values.length + 1);
    return checked(await callSpecificWorker(workers[0], "DEBUG_SWEEP_AGG", {
      key: p.key, anchor: p.anchor, probe: plan.probe, values: plan.values, results, step, source: p.source || "",
      seconds: (performance.now() - started) / 1000
    }));
  }

  async function debugDamage(p) {
    const workers = await activeDebugWorkers(), started = performance.now();
    const total = Math.max(1, Math.min(3000, parseInt(p.trials, 10) || 300)), window_ = Math.max(0, Number(p.window) || 0);
    const parts = splitRange(0, total, workers.length);
    const slices = await Promise.all(parts.map((part, i) => callSpecificWorker(workers[i], "DEBUG_DAMAGE_TRIALS", {
      ...debugFight(p), ability: p.ability, anchor: p.anchor, window: window_, first: part.first, count: part.count,
      want_reference: i === 0
    })));
    const hits = [];
    let reference = null;
    for (const slice of slices) {
      checked(slice);
      hits.push(...slice.hits);
      if (slice.reference) reference = slice.reference;
    }
    debugProgress("Replaying", total, total);
    return checked(await callSpecificWorker(workers[0], "DEBUG_DAMAGE_AGG", {
      ability: p.ability, anchor: p.anchor, window: window_, trials: hits, reference,
      seconds: (performance.now() - started) / 1000
    }));
  }

  // Runs one debugger route; null when the path is not a debugger route.
  async function handleDebugRoute(pathname, options) {
    const single = DEBUG_SINGLE_ROUTES[pathname];
    const pooled = { "/api/measure": debugMeasure, "/api/sweep": debugSweep, "/api/damage": debugDamage }[pathname];
    if (!single && !pooled) return null;
    const payload = options && options.body ? JSON.parse(options.body) : {};
    state.cancelRequested = false;
    try {
      const result = single ? await callPrimaryWorker(single, payload) : await pooled(payload);
      const isError = result && result.error !== undefined;
      return new Response(JSON.stringify(result), { status: isError ? 400 : 200, headers: { "Content-Type": "application/json" } });
    } catch (err) {
      if (state.cancelRequested) {
        return new Response(JSON.stringify({ cancelled: true, error: "Cancelled" }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      return new Response(JSON.stringify({ error: String(err && err.message || err) }), { status: 400, headers: { "Content-Type": "application/json" } });
    }
  }

  // --- Fetch Interceptor ---
  const originalFetch = window.fetch;

  window.fetch = async function (resource, options = {}) {
    const urlStr = typeof resource === "string" ? resource : (resource && resource.url) || "";

    const isCloudRoute =
      urlStr.startsWith("/api/auth/") ||
      urlStr.startsWith("/api/cloud/") ||
      urlStr.startsWith("/api/presets") ||
      urlStr.startsWith("/api/galactic_axiom/") ||
      urlStr.startsWith("/api/leaderboard/");

    if (state.mode === "native" || !urlStr.startsWith("/api/") || isCloudRoute) {
      return originalFetch.apply(this, arguments);
    }

    const url = new URL(urlStr, window.location.origin);
    const pathname = url.pathname;

    try {
      const isBuilder = window.location.pathname.includes("rotation_builder") || (document.title && document.title.includes("Rotation Builder"));

      if (pathname === "/api/launch_rotation_builder") {
        return new Response(JSON.stringify({ ok: true, url: "rotation_builder.html" }), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/catalog") {
        let result;
        const env = url.searchParams.get("env") || "live";
        if (isBuilder) {
          result = await callPrimaryWorker("GET_BUILDER_CATALOG", { env });
        } else {
          result = await callPrimaryWorker("GET_CATALOG", { env });
        }
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/class_gear") {
        const specPath = url.searchParams.get("spec_path") || "";
        const env = url.searchParams.get("env") || "live";
        const result = await callPrimaryWorker("GET_CLASS_GEAR", { spec_path: specPath, env });
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/build_stats") {
        const path = url.searchParams.get("path") || "";
        let statsObj = null;

        noteShown(state.customFiles, path);
        if (state.customFiles[path]) {
          try {
            const parsed = JSON.parse(state.customFiles[path]);
            statsObj = parsed.stats || parsed;
          } catch (_e) {}
        }

        if (statsObj) {
          return new Response(JSON.stringify({ ok: true, path, stats: statsObj }), {
            status: 200,
            headers: { "Content-Type": "application/json" }
          });
        }

        const result = await callPrimaryWorker("GET_BUILD_STATS", { path });
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/run_config") {
        const path = url.searchParams.get("path") || "";
        const env = url.searchParams.get("env") || "live";
        const action = isBuilder ? "LOAD_BUILDER_RUN_CONFIG" : "LOAD_RUN_CONFIG";
        const files = state.customFiles;
        const result = await callPrimaryWorker(action, { path, env });
        const isError = result && (result.error !== undefined);
        if (!isError) noteShown(files, path);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/rotation") {
        const path = url.searchParams.get("path") || "";
        const files = state.customFiles;
        const result = await callPrimaryWorker("LOAD_ROTATION", { path });
        const isError = result && (result.error !== undefined);
        if (!isError) noteShown(files, path);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/loadout") {
        const payload = JSON.parse(options.body || "{}");
        const result = await callPrimaryWorker("DISCOVER_LOADOUT", payload);
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/preview") {
        const payload = JSON.parse(options.body || "{}");
        const result = await callPrimaryWorker("RUN_ROTATION_PREVIEW", payload);
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/rotation/parse") {
        const payload = JSON.parse(options.body || "{}");
        const result = await callPrimaryWorker("PARSE_ROTATION", payload);
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/rotation/save") {
        const payload = JSON.parse(options.body || "{}");
        const classFolder = String(payload.class_folder || "assassin").trim().toLowerCase();
        const specFolder = String(payload.spec_folder || "hatred").trim().toLowerCase();
        const { filename, onConflict } = saveName(payload, "CustomRotation.json", "rotations");

        // Same normalization as the native server (the bridge calls build_rotation_file_data).
        const formatted = await callPrimaryWorker("FORMAT_ROTATION", {
          steps: payload.steps,
          pre_combat: payload.pre_combat,
          pull_conditions: payload.pull_conditions,
          pull_max_wait: payload.pull_max_wait,
          weave: payload.weave,
          blocks: payload.blocks,
          default_lead_time: payload.default_lead_time
        });
        if (!formatted || formatted.error !== undefined || typeof formatted.content !== "string") {
          return new Response(JSON.stringify({ error: (formatted && formatted.error) || "Could not format rotation." }), {
            status: 400,
            headers: { "Content-Type": "application/json" }
          });
        }
        const contentStr = formatted.content;

        // Saves go to the custom folder (same as the native server), never over a pre-set.
        const customPath = `data/rotations/custom/${classFolder}/${specFolder}/${filename}`;

        const { path, question } = placeFile(customPath, contentStr, onConflict);
        if (question) return question;
        await storeCustomFile(path, contentStr);
        return jsonAnswer({ ok: true, path, filename: baseName(path), storage_full: storageFull });
      }

      if (pathname === "/api/rotation/mirror") {
        const payload = JSON.parse(options.body || "{}");
        if (payload.target_filename) payload.target_filename = ownFileName(payload.target_filename, "rotations");
        const result = await callPrimaryWorker("MIRROR_ROTATION", payload);
        if (!result || result.error !== undefined) {
          return new Response(JSON.stringify({ error: (result && result.error) || "Mirror rotation failed." }), {
            status: 400,
            headers: { "Content-Type": "application/json" }
          });
        }
        if (!payload.suggest_only && result.path && typeof result.content === "string") {
          await storeCustomFile(result.path, result.content);
        }
        const { content, ...publicResult } = result;
        return new Response(JSON.stringify(publicResult), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/preview_stats") {
        const payload = JSON.parse(options.body || "{}");
        const result = await callPrimaryWorker("PREVIEW_STATS", payload);
        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/progress") {
        return new Response(JSON.stringify(state.latestProgress), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      const debugResponse = await handleDebugRoute(pathname, options);
      if (debugResponse) return debugResponse;

      if (pathname === "/api/simulate_cancel") {
        cancelActiveSimulation();
        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/simulate") {
        const payload = JSON.parse(options.body || "{}");
        let result;
        state.cancelRequested = false;

        try {
          if (payload.mode === "BATCH" && (parseInt(payload.iterations, 10) || 50) > 1) {
            result = await executeBatchMultiCore(payload);
          } else {
            state.latestProgress = {
              running: true,
              mode: "TEST",
              completed: 0,
              total: 1,
              pct: 0.0
            };
            result = await callPrimaryWorker("SIMULATE", payload);
          }
        } catch (err) {
          if (state.cancelRequested) {
            return new Response(JSON.stringify({ cancelled: true }), {
              status: 200,
              headers: { "Content-Type": "application/json" }
            });
          }
          throw err;
        } finally {
          // Any exit (success, cancel or a worker error) ends the "running" state the progress bar reads.
          state.latestProgress.running = false;
        }

        const isError = result && (result.error !== undefined);
        return new Response(JSON.stringify(result), {
          status: isError ? 400 : 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/custom_file/import") {
        const payload = JSON.parse(options.body || "{}");
        const category = String(payload.category || "rotations").trim().toLowerCase();
        const filename = ownFileName(payload.filename || "custom.json", category);

        // These come from the imported file: a plain folder name, never a path.
        const folderName = (value) => cleanName(String(value || "").trim().toLowerCase().replace(/^.*[\\/]/, "").replace(/^\.+$/, ""), 40);
        const classFolder = folderName(payload.class_folder);
        const specFolder = folderName(payload.spec_folder);

        let relFolder = "data/rotations/custom";
        if (category === "choices") relFolder = "data/Choices/custom";
        else if (category === "builds") relFolder = "data/builds/custom";
        else if (category === "run_config") relFolder = "data/run_config/custom";

        if (classFolder && specFolder && (category === "rotations" || category === "choices")) {
          relFolder += `/${classFolder}/${specFolder}`;
        }

        let importContent = payload.content;
        if (category === "run_config" && typeof importContent === "object" && importContent !== null) {
          if (!importContent.spec_path && (importContent.run_config || importContent.config)) {
            importContent = importContent.run_config || importContent.config;
          }
        }

        const vPath = `${relFolder}/${filename}`;
        let contentStr = typeof importContent === "string" ? importContent : JSON.stringify(importContent, null, 2);
        let warnings = [];
        if (category === "rotations") {
          const checked = await callPrimaryWorker("CHECK_ROTATION_FILE", { content: importContent });
          if (checked.error !== undefined) {
            return new Response(JSON.stringify({ error: checked.error }), { status: 400, headers: { "Content-Type": "application/json" } });
          }
          ({ content: contentStr, warnings } = checked);
        }

        const { path, question } = placeFile(vPath, contentStr, payload.on_conflict);
        if (question) return question;
        await storeCustomFile(path, contentStr);
        return jsonAnswer({ ok: true, path, filename: baseName(path), warnings });
      }

      if (pathname === "/api/custom_file/delete") {
        const payload = JSON.parse(options.body || "{}");
        const vPath = String(payload.path || "").trim();
        // Pre-set files are never deleted (removing one from the workers would hide it until reload).
        if (!`/${vPath}`.includes("/custom/")) {
          return new Response(JSON.stringify({ error: "Only files under a custom folder can be deleted." }), {
            status: 400,
            headers: { "Content-Type": "application/json" }
          });
        }

        // Only the exact path: other custom files may share this basename.
        await storeCustomFile(vPath, null);

        return new Response(JSON.stringify({ ok: true, path: vPath }), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/run_config/mirror") {
        const payload = JSON.parse(options.body || "{}");
        if (payload.filename) payload.filename = ownFileName(payload.filename, "run_config");
        if (!payload.suggest_only && !payload.rotation_filename) {
          const names = await callPrimaryWorker("MIRROR_RUN_CONFIG", { ...payload, suggest_only: true });
          if (names?.suggested_rotation_filename) payload.rotation_filename = ownFileName(names.suggested_rotation_filename, "rotations");
        }
        const result = await callPrimaryWorker("MIRROR_RUN_CONFIG", payload);
        if (!result || result.error !== undefined) {
          return new Response(JSON.stringify({ error: (result && result.error) || "Mirror run config failed." }), {
            status: 400,
            headers: { "Content-Type": "application/json" }
          });
        }
        if (!payload.suggest_only) {
          if (result.path && typeof result.content === "string") {
            await storeCustomFile(result.path, result.content);
          }
          if (result.rotation_path && typeof result.rotation_content === "string") {
            await storeCustomFile(result.rotation_path, result.rotation_content);
          }
        }
        const { content, rotation_content, ...publicResult } = result;
        return new Response(JSON.stringify(publicResult), {
          status: 200,
          headers: { "Content-Type": "application/json" }
        });
      }

      if (pathname === "/api/run_config/save" || pathname === "/api/build_stats/save") {
        const payload = JSON.parse(options.body || "{}");
        const isBuild = pathname === "/api/build_stats/save";
        const { filename, onConflict } = saveName(payload, isBuild ? "custom_build.json" : "custom_config.json", isBuild ? "builds" : "run_config");

        let content = isBuild ? payload.stats : (payload.run_config || payload.config);
        if (!content || typeof content !== "object" || Array.isArray(content)) {
          return new Response(JSON.stringify({ error: (isBuild ? "stats" : "run_config") + " must be a JSON object." }), {
            status: 400,
            headers: { "Content-Type": "application/json" }
          });
        }
        if (isBuild) {
          // Same cleaning as the native route: drop weapon ranges and blanks, coerce numbers.
          const weaponKeys = ["Main_hand_min", "Main_hand_max", "Off_hand_min", "Off_hand_max"];
          const clean = {};
          for (const [k, v] of Object.entries(content)) {
            if (weaponKeys.includes(k)) continue;
            if (v === null || v === undefined || String(v).trim() === "") continue;
            const num = Number(v);
            if (Number.isFinite(num)) clean[String(k)] = num;
          }
          content = clean;
        }

        // Stored as a custom file (same folders the catalog and the storage loader use), so it shows up in the lists.
        const wanted = (isBuild ? "data/builds/custom/" : "data/run_config/custom/") + filename;
        const contentStr = JSON.stringify(content, null, 2);
        const { path, question } = placeFile(wanted, contentStr, onConflict);
        if (question) return question;
        await storeCustomFile(path, contentStr);

        // Also offer a download copy as a backup.
        downloadFile(baseName(path), contentStr);

        return jsonAnswer({ ok: true, path, filename: baseName(path), downloaded: true });
      }

      return new Response(JSON.stringify({ error: `Unhandled WASM route: ${pathname}` }), {
        status: 404,
        headers: { "Content-Type": "application/json" }
      });

    } catch (err) {
      console.error(`[Pyodide Fetch Error] ${pathname}:`, err);
      return new Response(JSON.stringify({ error: err.toString() }), {
        status: 500,
        headers: { "Content-Type": "application/json" }
      });
    }
  };

  // --- Boot Primary Worker Immediately ---
  if (state.mode === "pyodide") {
    showLoadingOverlay("Initializing Python WebAssembly environment...");
    sharedPresetsSettled = Promise.race([loadSharedPresets(), new Promise((resolve) => setTimeout(resolve, 5000))]);
    try {
      const primaryWorker = createWorkerInstance(0);
      state.workers.push(primaryWorker);
    } catch (err) {
      hideLoadingOverlay();
      console.error("Failed to start primary Web Worker:", err);
      alert("Failed to initialize Pyodide Web Worker:\n" + err.message);
      if (rejectReady) rejectReady(err);
    }
  }

  // --- Cloud Account & Cross-Device Sync (Discord OAuth + Cloudflare D1) ---
  // What the files here and in the cloud last had in common: the cloud's version (updated_at, started_at), a hash of
  // every file in it, and the paths deleted here since. A file that differs from its hash was changed here. A missing
  // record is always safe: nothing is overwritten or deleted without one.
  const CLOUD_SYNCED_KEY = "swtor_cloud_synced";
  // Discord ID the files in "swtor_custom_files" belong to (absent: nobody's yet)
  const CLOUD_OWNER_KEY = "swtor_cloud_owner_id";
  // Files set aside while another account uses this browser: prefix + Discord ID, or prefix + "local"
  const SHELF_PREFIX = "swtor_custom_files_shelf:";
  // Set while the user is signed out on purpose (also by the leaderboard and Galactic Axiom pages).
  const SIGNED_OUT_KEY = "swtor_cloud_signed_out";
  const cloudState = {
    checked: false,
    expired: false, // the sign-in ended without the user signing out
    available: false,
    oauthConfigured: false,
    signedIn: false,
    user: null,
    status: "idle", // idle | syncing | synced | offline | error | off
    syncEnabled: true, // false after "Delete Cloud Saves", until the user turns sync on again
    synced: null, // the record of CLOUD_SYNCED_KEY while it cannot be stored
    checkedAt: 0, // when the last check of the cloud began
    byteSize: 0,
    maxBytes: 1024 * 1024,
    saveTimer: null,
    lastError: ""
  };

  function readSynced() {
    let synced = cloudState.synced;
    try {
      synced = synced || JSON.parse(localStorage.getItem(CLOUD_SYNCED_KEY));
    } catch (_e) {}
    return synced || { updated_at: 0, started_at: 0, files: {}, deleted: [] };
  }

  function writeSynced(synced) {
    cloudState.synced = synced;
    try {
      localStorage.removeItem(CLOUD_SYNCED_KEY);
      // Never stored without the files it describes: after a reload, the older files left there would pass for edits.
      if (!synced || storageFull) return;
      localStorage.setItem(CLOUD_SYNCED_KEY, JSON.stringify(synced));
      cloudState.synced = null;
    } catch (_e) {}
  }

  // Also noted when the cloud is not known to have the file: its first upload may be under way.
  function noteDeleted(path) {
    if (!getFilesOwner()) return;
    const synced = readSynced();
    writeSynced({ ...synced, deleted: [...synced.deleted, path] });
  }

  // Tells two versions of a file apart (cyrb53, 53 bits); not meant to resist forgery.
  function contentHash(text) {
    let h1 = 0xdeadbeef;
    let h2 = 0x41c6ce57;
    for (let i = 0; i < text.length; i++) {
      const code = text.charCodeAt(i);
      h1 = Math.imul(h1 ^ code, 2654435761);
      h2 = Math.imul(h2 ^ code, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return 4294967296 * (2097151 & h2) + (h1 >>> 0);
  }

  function getFilesOwner() {
    try {
      return localStorage.getItem(CLOUD_OWNER_KEY) || "";
    } catch (_e) {
      return "";
    }
  }

  function rememberSignedOut(signedOut) {
    try {
      if (signedOut) localStorage.setItem(SIGNED_OUT_KEY, "1");
      else localStorage.removeItem(SIGNED_OUT_KEY);
    } catch (_e) {}
  }

  // To call when the server says nobody is signed in: did a sign-in run out, or did the user sign out?
  function noteSignInEnded() {
    let signedOut = null;
    try {
      signedOut = localStorage.getItem(SIGNED_OUT_KEY);
    } catch (_e) {}
    cloudState.expired = Boolean(getFilesOwner()) && !signedOut;
  }

  function readShelf(owner) {
    try {
      const shelf = JSON.parse(localStorage.getItem(SHELF_PREFIX + owner) || "null");
      if (shelf && shelf.files && typeof shelf.files === "object") return shelf; // names are cleaned once they are back
    } catch (_e) {}
    return { files: {}, synced: null };
  }

  // A leaderboard build opened with "Load & Verify" is written before the account check: it goes with the reader.
  function openedLeaderboardFiles(files) {
    const config = new URLSearchParams(window.location.search).get("config") || "";
    const match = /lb_(?:[a-z0-9_]+_)?([0-9a-f]{8})\.json$/.exec(config);
    if (!match) return {};
    return Object.fromEntries(
      Object.entries(files).filter(([k]) => k.includes("/lb_") && k.endsWith(`_${match[1]}.json`))
    );
  }

  /**
   * Makes the files in this browser belong to the signed-in account before anything is synced. Files of
   * another account are set aside, never uploaded. Returns false when the browser could not store that.
   */
  async function claimLocalFiles(userId) {
    const owner = getFilesOwner();
    if (owner === userId) return true;

    const current = currentFiles();
    const own = ownFiles(current);
    const count = Object.keys(own).length;
    const synced = readSynced();
    const mine = readShelf(userId);
    let files = mine.files;
    let shelveAs = owner || "local";

    if (!owner && count > 0 && window.confirm(
      `This browser has ${count} saved file(s) that are not linked to an account.\n\n` +
      "OK: add them to your Discord account's cloud saves.\n" +
      "Cancel: set them aside. They come back when you use \"Sign Out & Remove My Files\"."
    )) {
      files = mergeFiles(own, mine.files, { files: {}, deleted: [] }).files;
      shelveAs = "";
    }

    try {
      if (shelveAs && (count > 0 || synced.deleted.length > 0)) {
        // Written before the current files are replaced, so a full browser storage cannot lose them.
        const shelf = readShelf(shelveAs);
        localStorage.setItem(SHELF_PREFIX + shelveAs, JSON.stringify({
          files: { ...shelf.files, ...own },
          synced: owner ? synced : null
        }));
      }
      files = { ...files, ...openedLeaderboardFiles(current) };
      writeSynced(null);
      localStorage.setItem("swtor_custom_files", JSON.stringify(files));
      localStorage.setItem(CLOUD_OWNER_KEY, userId);
      localStorage.removeItem(SHELF_PREFIX + userId);
    } catch (_e) {
      return false;
    }
    storageFull = false;
    writeSynced(mine.synced);
    await replaceFiles(currentFiles());
    return true;
  }

  // Another tab can sign in as someone else at any time: check right before reading or writing.
  function ownsLocalFiles() {
    return Boolean(cloudState.signedIn && cloudState.user && getFilesOwner() === cloudState.user.id);
  }

  async function handleAccountChange() {
    cloudState.signedIn = false;
    cloudState.user = null;
    cloudState.checked = false;
    if (cloudState.saveTimer) clearTimeout(cloudState.saveTimer);
    cloudState.saveTimer = null;
    await initCloudAuthAndSync();
  }

  function setSyncOff() {
    cloudState.syncEnabled = false;
    cloudState.byteSize = 0;
    if (cloudState.saveTimer) clearTimeout(cloudState.saveTimer);
    cloudState.saveTimer = null;
    writeSynced(null);
    setCloudStatus("off");
  }

  async function deleteCloudData(scope) {
    const all = scope === "all";
    const ok = window.confirm(
      (all
        ? "Delete your cloud saves AND all your DPS Leaderboard entries?"
        : "Delete all saved rotations and configs from your cloud account?") +
      "\n\nThis cannot be undone. Cloud sync is turned off on all your devices until you turn it on again. " +
      "We keep only your Discord ID with that setting. Files in this browser are not touched." +
      (all ? " Galactic Axiom images are not included." : "")
    );
    if (!ok || !cloudState.user) return;
    try {
      const query = new URLSearchParams({ user_id: cloudState.user.id, scope: all ? "all" : "saves" });
      const res = await originalFetch(`/api/cloud/files?${query}`, { method: "DELETE" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setSyncOff();
      window.alert(all
        ? `Deleted your cloud saves and ${data.deleted_leaderboard_entries} leaderboard entries.`
        : "Deleted your cloud saves.");
    } catch (err) {
      window.alert(`Nothing was deleted: ${(err && err.message) || err}`);
    }
  }

  async function signOut() {
    try {
      const res = await originalFetch("/api/auth/logout", { method: "POST" });
      if (!res.ok) return false;
    } catch (_e) {
      return false;
    }
    rememberSignedOut(true);
    if (cloudState.saveTimer) clearTimeout(cloudState.saveTimer);
    cloudState.saveTimer = null;
    cloudState.signedIn = false;
    cloudState.user = null;
    cloudState.status = "idle";
    updateCloudSyncUI();
    return true;
  }

  async function signOutAndRemoveFiles() {
    if (!window.confirm(cloudState.syncEnabled
      ? "Save your files to the cloud, sign out, and remove them from this browser?"
      : "Cloud sync is off, so your files exist only in this browser.\n\nSign out and permanently delete them?")) return;
    if (!ownsLocalFiles()) {
      await handleAccountChange();
      return;
    }
    const userId = cloudState.user.id;
    if (cloudState.syncEnabled && !(await syncWithCloud())) {
      window.alert("Your files could not be saved to the cloud, so nothing was removed and you are still signed in.");
      return;
    }
    const savedFiles = JSON.stringify(currentFiles());
    if (!(await signOut())) {
      window.alert("Signing out failed, so nothing was removed.");
      return;
    }
    if (getFilesOwner() !== userId || JSON.stringify(currentFiles()) !== savedFiles) {
      window.alert("You are signed out, but your files changed in the meantime and were kept in this browser.");
      return;
    }
    const unowned = readShelf("local").files;
    try {
      writeSynced(null);
      localStorage.setItem("swtor_custom_files", JSON.stringify(unowned));
      localStorage.removeItem(CLOUD_OWNER_KEY);
      localStorage.removeItem(SHELF_PREFIX + userId);
      localStorage.removeItem(SHELF_PREFIX + "local");
    } catch (_e) {
      window.alert("You are signed out, but your files could not be removed from this browser.");
      return;
    }
    await replaceFiles(currentFiles());
  }

  /**
   * Joins the files here with the cloud's. A file changed on one side only takes that side's version or deletion.
   * Changed on both sides, an edit beats a deletion, and two different edits are both kept: the cloud's under
   * another name. Returns the files and the [path, copy] pairs kept that way.
   */
  function mergeFiles(local, cloud, synced) {
    const files = {};
    const copies = [];
    for (const path of new Set([...Object.keys(local), ...Object.keys(cloud)])) {
      const here = local[path];
      const there = cloud[path];
      const base = synced.files[path];
      const changedHere = here === undefined ? synced.deleted.includes(path) : contentHash(here) !== base;
      const changedThere = there === undefined ? base !== undefined : contentHash(there) !== base;
      if (changedHere && changedThere && here !== undefined && there !== undefined && here !== there) {
        copies.push([path, copyPath(path, there, local, cloud)]);
      }
      const result = !changedHere ? there : !changedThere ? here : (here ?? there);
      if (result !== undefined) files[path] = result;
    }
    for (const [path, copy] of copies) files[copy] = cloud[path];
    return { files, copies };
  }

  function formatKb(bytes) {
    const kb = Math.max(0, Number(bytes) || 0) / 1024;
    return kb < 10 ? `${kb.toFixed(1)} KB` : `${Math.round(kb)} KB`;
  }

  let cloudMenu = null;
  document.addEventListener("click", () => {
    if (cloudMenu) cloudMenu.style.display = "none";
  });

  function setCloudStatus(status, error = "") {
    cloudState.status = status;
    cloudState.lastError = error;
    updateCloudSyncUI();
  }

  function loginUrl() {
    return `/api/auth/login?return_to=${encodeURIComponent(window.location.pathname + window.location.search)}`;
  }

  function downloadFile(name, content) {
    const url = URL.createObjectURL(new Blob([content], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  }

  // Files, or versions of them, that exist only in this open tab.
  function hasUnstoredWork() {
    return storageFull && !(cloudState.signedIn && cloudState.status === "synced");
  }

  // The warning to show, if any: { kind, text, button, act } (act: what the button does, or the address it opens).
  function currentNotice() {
    if (hasUnstoredWork()) {
      return {
        kind: "unstored",
        text: "Not saved: this browser's storage is full. Your latest changes exist only in this open tab and are lost when you close it. Download them, or delete files you no longer need.",
        button: "Download unsaved files",
        act: () => {
          const stored = loadCustomFilesFromStorage();
          for (const [path, content] of Object.entries(state.customFiles)) {
            if (stored[path] !== content) downloadFile(baseName(path), content);
          }
        }
      };
    }
    if (storageFull) {
      return { kind: "full", text: "This browser's storage is full. Your latest changes are saved in the cloud, but not in this browser. Delete files you no longer need." };
    }
    if (cloudState.expired) {
      return {
        kind: "expired",
        text: "Your Discord sign-in has expired. New changes are saved in this browser only, not in the cloud or on your other devices.",
        button: "Sign in again",
        act: loginUrl()
      };
    }
    return null;
  }

  let noticeBox = null;
  function updateNotice() {
    if (state.mode !== "pyodide" || !document.body || (window.top && window.top !== window)) return;
    let notice = currentNotice();
    if (notice && notice.kind === hiddenNotice) notice = null;
    if (!noticeBox) {
      if (!notice) return;
      noticeBox = document.createElement("div");
      noticeBox.setAttribute("role", "alert");
      noticeBox.style.cssText = "position:fixed; left:50%; bottom:70px; transform:translateX(-50%); z-index:10000; box-sizing:border-box;"
        + "width:min(620px, calc(100vw - 24px)); padding:10px 14px; gap:10px; align-items:center; flex-wrap:wrap; border-radius:6px;"
        + "border:1px solid var(--amber, #f59e0b); background:var(--bg-panel, #0f172a); color:var(--text-main, #f1f5f9);"
        + "font-size:13px; line-height:1.4; box-shadow:0 8px 24px rgba(0,0,0,0.45);";
      document.body.appendChild(noticeBox);
    }
    const kind = notice ? notice.kind : "";
    if (noticeBox.shownKind === kind) return;
    noticeBox.shownKind = kind;
    noticeBox.textContent = "";
    noticeBox.style.display = notice ? "flex" : "none";
    if (!notice) return;
    const text = document.createElement("span");
    text.textContent = notice.text;
    text.style.flex = "1 1 300px";
    noticeBox.appendChild(text);
    const buttonStyle = "padding:5px 10px; border-radius:4px; border:1px solid var(--border, #334155); font-size:12px;"
      + "background:var(--bg-input, #1e293b); color:inherit; cursor:pointer; text-decoration:none;";
    if (notice.button) {
      const isLink = typeof notice.act === "string";
      const button = document.createElement(isLink ? "a" : "button");
      button.textContent = notice.button;
      button.style.cssText = buttonStyle;
      if (isLink) button.href = notice.act;
      else button.addEventListener("click", notice.act);
      noticeBox.appendChild(button);
    }
    const close = document.createElement("button");
    close.type = "button";
    close.textContent = "Close";
    close.style.cssText = buttonStyle;
    close.addEventListener("click", () => {
      if (kind === "expired") {
        // The user knows: from now on this is the same as having signed out.
        rememberSignedOut(true);
        cloudState.expired = false;
      } else {
        hiddenNotice = kind; // until the next save that does not fit
      }
      updateNotice();
    });
    noticeBox.appendChild(close);
  }

  window.addEventListener("beforeunload", (e) => {
    if (!hasUnstoredWork()) return;
    e.preventDefault();
    e.returnValue = ""; // older browsers need it set to show the leave-page prompt
  });

  function privacyLink(text) {
    const a = document.createElement("a");
    a.href = "privacy.html";
    a.target = "_blank"; // keeps unsaved work on this page
    a.rel = "noopener";
    a.textContent = text;
    a.style.fontSize = "11px";
    a.style.padding = "5px 8px";
    a.style.color = "var(--text-muted, #94a3b8)";
    return a;
  }

  function updateCloudSyncUI() {
    if (state.mode !== "pyodide") return;
    updateNotice();
    if (!cloudState.available || (!cloudState.signedIn && !cloudState.oauthConfigured)) {
      const existing = document.getElementById("swtor-cloud-auth-container");
      if (existing) existing.remove();
      return;
    }

    const headerControls = document.querySelector(".header-controls") || document.querySelector("header");
    if (!headerControls) return;

    let container = document.getElementById("swtor-cloud-auth-container");
    if (!container) {
      container = document.createElement("div");
      container.id = "swtor-cloud-auth-container";
      container.style.position = "relative";
      container.style.display = "inline-flex";
      container.style.alignItems = "center";
      container.style.marginLeft = "4px";

      const coreSel = document.getElementById("swtor-core-selector-container");
      const badge = document.getElementById("swtor-backend-badge");
      const anchor = coreSel || badge;
      if (anchor && anchor.parentNode === headerControls) {
        headerControls.insertBefore(container, anchor.nextSibling);
      } else {
        headerControls.appendChild(container);
      }
    }

    // Drawn again only when something changed: a check in the background must not take away a button being clicked.
    const view = JSON.stringify([cloudState.user, cloudState.status, cloudState.lastError, cloudState.syncEnabled, cloudState.byteSize]);
    if (view === container.shownView) return;
    container.shownView = view;
    container.textContent = "";

    if (!cloudState.signedIn) {
      const loginBtn = document.createElement("a");
      loginBtn.href = loginUrl();
      loginBtn.textContent = "Sign in with Discord";
      loginBtn.title = "Uses Discord only to identify your saves (username & avatar). We never see your email or password, and you can delete your cloud saves and leaderboard entries anytime.";
      loginBtn.style.fontSize = "11px";
      loginBtn.style.fontWeight = "600";
      loginBtn.style.padding = "3px 8px";
      loginBtn.style.borderRadius = "4px";
      loginBtn.style.border = "1px solid #5865F2";
      loginBtn.style.background = "rgba(88, 101, 242, 0.18)";
      loginBtn.style.color = "var(--text-main, #f1f5f9)";
      loginBtn.style.textDecoration = "none";
      loginBtn.style.display = "inline-flex";
      loginBtn.style.alignItems = "center";
      loginBtn.style.gap = "5px";
      loginBtn.style.cursor = "pointer";
      container.appendChild(loginBtn);
      container.appendChild(privacyLink("Privacy"));
      return;
    }

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.style.fontSize = "11px";
    trigger.style.fontWeight = "600";
    trigger.style.padding = "2px 8px";
    trigger.style.borderRadius = "4px";
    trigger.style.border = "1px solid var(--border, #334155)";
    trigger.style.background = "var(--bg-input, #1e293b)";
    trigger.style.color = "var(--text-main, #f1f5f9)";
    trigger.style.display = "inline-flex";
    trigger.style.alignItems = "center";
    trigger.style.gap = "6px";
    trigger.style.cursor = "pointer";

    if (cloudState.user && cloudState.user.avatar_url) {
      const img = document.createElement("img");
      img.src = cloudState.user.avatar_url;
      img.alt = "";
      img.width = 16;
      img.height = 16;
      img.style.borderRadius = "50%";
      trigger.appendChild(img);
    }

    const nameSpan = document.createElement("span");
    nameSpan.textContent = (cloudState.user && cloudState.user.username) || "Account";
    trigger.appendChild(nameSpan);

    const statusSpan = document.createElement("span");
    statusSpan.style.fontSize = "10px";
    statusSpan.style.padding = "1px 5px";
    statusSpan.style.borderRadius = "3px";
    if (cloudState.status === "syncing") {
      statusSpan.textContent = "Syncing...";
      statusSpan.style.color = "var(--amber, #f59e0b)";
    } else if (cloudState.status === "offline") {
      statusSpan.textContent = "Offline";
      statusSpan.style.color = "var(--amber, #f59e0b)";
    } else if (cloudState.status === "error") {
      statusSpan.textContent = "Sync Error";
      statusSpan.style.color = "var(--red, #ef4444)";
      statusSpan.title = cloudState.lastError || "Cloud sync failed";
    } else if (cloudState.status === "off") {
      statusSpan.textContent = "Sync Off";
      statusSpan.style.color = "var(--text-muted, #94a3b8)";
      statusSpan.title = "You deleted your cloud saves. Files stay in this browser only until you turn sync on.";
    } else {
      statusSpan.textContent = "Synced";
      statusSpan.style.color = "var(--green, #22c55e)";
    }
    trigger.appendChild(statusSpan);

    const menu = document.createElement("div");
    menu.style.display = "none";
    menu.style.position = "absolute";
    menu.style.top = "calc(100% + 4px)";
    menu.style.right = "0";
    menu.style.minWidth = "190px";
    menu.style.background = "var(--bg-panel, #0f172a)";
    menu.style.border = "1px solid var(--border, #334155)";
    menu.style.borderRadius = "6px";
    menu.style.padding = "6px";
    menu.style.boxShadow = "0 8px 24px rgba(0,0,0,0.45)";
    menu.style.zIndex = "9999";
    menu.style.flexDirection = "column";
    menu.style.gap = "4px";

    const usageLine = document.createElement("div");
    usageLine.style.fontSize = "11px";
    usageLine.style.color = "var(--text-muted, #94a3b8)";
    usageLine.style.padding = "4px 6px";
    usageLine.style.borderBottom = "1px solid var(--border, #334155)";
    usageLine.textContent = `Cloud storage: ${formatKb(cloudState.byteSize)} / ${formatKb(cloudState.maxBytes)}`;
    menu.appendChild(usageLine);

    function makeMenuBtn(label, onClick, isDanger) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = label;
      btn.style.width = "100%";
      btn.style.textAlign = "left";
      btn.style.fontSize = "11px";
      btn.style.padding = "5px 8px";
      btn.style.border = "none";
      btn.style.borderRadius = "4px";
      btn.style.background = "transparent";
      btn.style.color = isDanger ? "var(--red, #f87171)" : "var(--text-main, #f1f5f9)";
      btn.style.cursor = "pointer";
      btn.addEventListener("mouseenter", () => { btn.style.background = "rgba(148,163,184,0.14)"; });
      btn.addEventListener("mouseleave", () => { btn.style.background = "transparent"; });
      btn.addEventListener("click", async () => {
        menu.style.display = "none";
        await onClick();
      });
      return btn;
    }

    if (cloudState.user && cloudState.user.is_axiom_uploader) {
      menu.appendChild(makeMenuBtn("Presets for Everyone", openPresetManager, false));
    }
    if (cloudState.syncEnabled) {
      menu.appendChild(makeMenuBtn("Sync Now", () => {
        setCloudStatus("syncing");
        return syncWithCloud();
      }, false));
    } else {
      menu.appendChild(makeMenuBtn("Turn Cloud Sync On", () => syncWithCloud(true), false));
    }
    menu.appendChild(makeMenuBtn("Delete Cloud Saves", () => deleteCloudData("saves"), true));
    menu.appendChild(makeMenuBtn("Delete All My Data", () => deleteCloudData("all"), true));
    menu.appendChild(makeMenuBtn("Sign Out", async () => {
      if (!(await signOut())) window.alert("Signing out failed. Please try again.");
    }, false));
    menu.appendChild(makeMenuBtn("Sign Out & Remove My Files", signOutAndRemoveFiles, true));
    menu.appendChild(privacyLink("What we store (Privacy)"));

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      menu.style.display = menu.style.display === "none" ? "flex" : "none";
    });

    cloudMenu = menu;
    container.appendChild(trigger);
    container.appendChild(menu);
  }

  // --- Presets for everyone (Axiom members; functions/api/presets.js checks the role and the files again) ---

  async function presetRequest(method, body) {
    const res = await originalFetch("/api/presets", {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    await loadSharedPresets();
    return data;
  }

  async function readEngineFile(path) {
    const { content } = await callPrimaryWorker("READ_VIRTUAL_FILE", { path });
    return JSON.parse(content.replace(/^\uFEFF/, ""));
  }

  // A run config of the user together with its rotation and stats, after the engine could load it.
  async function gatherPreset(path) {
    await syncWorkers();
    const config = await readEngineFile(path);
    if (!config.rotation_path) throw new Error("This setup has no rotation. Pick one in the simulator and save the setup again.");
    const loaded = await callPrimaryWorker("LOAD_RUN_CONFIG", { path, env: "live" });
    if (loaded.error !== undefined) throw new Error(`The simulator cannot load this setup: ${loaded.error}`);
    const rotation = await readEngineFile(config.rotation_path);
    const checked = await callPrimaryWorker("CHECK_ROTATION_FILE", { content: rotation });
    if (checked.error !== undefined) throw new Error(`The rotation has a problem: ${checked.error}`);
    const file = await readEngineFile(config.stats_path);
    const stats = { ...(file.stats || file), ...config.stats_override };
    for (const key of ["Main_hand_min", "Main_hand_max", "Off_hand_min", "Off_hand_max"]) delete stats[key];
    return { run_config: config, rotation, stats, warnings: checked.warnings || [] };
  }

  const NEW_PRESET = "+new";

  async function openPresetManager() {
    const make = (tag, text, css) => {
      const el = document.createElement(tag);
      if (text) el.textContent = text;
      if (css) el.style.cssText = css;
      return el;
    };
    const field = "width:100%; box-sizing:border-box; padding:6px 8px; margin:3px 0 10px; border-radius:4px; font-size:13px;"
      + "border:1px solid var(--border, #334155); background:var(--bg-input, #1e293b); color:inherit;";
    const small = "padding:3px 8px; border-radius:4px; font-size:12px; cursor:pointer;"
      + "border:1px solid var(--border, #334155); background:var(--bg-input, #1e293b); color:inherit;";
    const muted = "font-size:12px; color:var(--text-muted, #94a3b8);";

    const backdrop = make("div", "", "position:fixed; inset:0; z-index:10001; display:flex; align-items:center; justify-content:center; background:rgba(0,0,0,0.55);");
    const box = make("div", "", "width:min(560px, calc(100vw - 24px)); max-height:calc(100vh - 48px); overflow:auto; box-sizing:border-box; padding:18px;"
      + "border-radius:8px; border:1px solid var(--border, #334155); background:var(--bg-panel, #0f172a); color:var(--text-main, #f1f5f9); font-size:13px; line-height:1.45;");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-label", "Presets for everyone");
    const close = () => backdrop.remove();
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
    backdrop.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });

    const top = make("div", "", "display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;");
    const closeBtn = make("button", "Close", small);
    closeBtn.addEventListener("click", close);
    top.append(make("strong", "Presets for everyone", "font-size:15px;"), closeBtn);

    const setupSelect = make("select", "", field);
    const targetSelect = make("select", "", field);
    const nameInput = make("input", "", field);
    nameInput.placeholder = "Name of the new preset";
    nameInput.maxLength = 60;
    nameInput.setAttribute("aria-label", "Name of the new preset");
    const publish = make("button", "Update for everyone", `${small} padding:7px 14px; font-weight:600; background:var(--accent, #ff7818); color:#fff;`);
    const status = make("div", "", "min-height:20px; margin:8px 0;");
    status.setAttribute("role", "status");
    const list = make("div");

    const labelled = (text, control) => {
      const label = make("label", text, "display:block; font-weight:600;");
      label.appendChild(control);
      return label;
    };
    box.append(
      top,
      make("p", "Pick a setup you saved. Its rotation and stats go along, and everyone who opens the site gets it.", `${muted} margin:0 0 12px;`),
      labelled("Your saved setup", setupSelect),
      labelled("Preset to replace", targetSelect),
      nameInput, publish, status,
      make("strong", "Changed online"),
      list
    );
    backdrop.appendChild(box);
    document.body.appendChild(backdrop);
    closeBtn.focus?.();

    const option = (value, text) => {
      const el = make("option", text);
      el.value = value;
      return el;
    };
    const say = (text, isError) => {
      status.textContent = text;
      status.style.color = isError ? "var(--red, #f87171)" : "var(--green, #22c55e)";
    };
    const when = (ms) => new Date(ms).toLocaleString();
    const files = ownFiles(currentFiles());
    let presets = [];
    let busy = false;

    const showName = () => { nameInput.style.display = targetSelect.value === NEW_PRESET ? "block" : "none"; };
    targetSelect.addEventListener("change", showName);
    // Starts with the built-in preset of the chosen setup's discipline.
    const suggestTarget = () => {
      let spec = "";
      try { spec = JSON.parse(files[setupSelect.value]).spec_path; } catch (_e) {}
      const match = presets.find((preset) => preset.built_in && preset.spec_path === spec);
      targetSelect.value = match ? match.name : NEW_PRESET;
      showName();
    };
    setupSelect.addEventListener("change", suggestTarget);

    // One thing at a time: a second click while the first is being saved would only run into a conflict.
    const run = async (work) => {
      if (busy) return;
      busy = true;
      publish.disabled = true;
      try {
        const done = await work();
        if (done) say(done);
      } catch (err) {
        say(String((err && err.message) || err), true);
      }
      try {
        await refresh();
      } catch (err) {
        say(String((err && err.message) || err), true);
      }
      busy = false;
      publish.disabled = !setupSelect.value;
    };

    async function fetchManaged(query) {
      const res = await originalFetch(`/api/presets?${query}`, { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      return data;
    }

    async function showHistory(preset, place) {
      const { versions } = await fetchManaged(`history=${encodeURIComponent(preset.name)}`);
      place.textContent = "";
      for (const version of versions) {
        const row = make("div", "", "display:flex; justify-content:space-between; gap:8px; align-items:center; padding:3px 0 3px 12px;");
        const what = version.removed ? (preset.built_in ? "built-in version" : "deleted") : "saved";
        row.appendChild(make("span", `${when(version.saved_at)}: ${what}${version.saved_by ? ` by ${version.saved_by}` : ""}`, muted));
        if (version.id === preset.version) {
          row.appendChild(make("span", "In use", muted));
        } else if (!version.removed) {
          const restore = make("button", "Restore", small);
          restore.addEventListener("click", () => run(async () => {
            if (!window.confirm(`Give everyone the ${preset.name} preset from ${when(version.saved_at)}?`)) return "";
            await presetRequest("POST", { name: preset.name, base_version: preset.version, restore: version.id });
            return `${preset.name} is restored for everyone.`;
          }));
          row.appendChild(restore);
        }
        place.appendChild(row);
      }
    }

    async function refresh() {
      presets = (await fetchManaged("manage=1")).presets;
      const chosen = targetSelect.value;
      targetSelect.textContent = "";
      for (const preset of presets) targetSelect.appendChild(option(preset.name, preset.name.replace(/_/g, " ")));
      targetSelect.appendChild(option(NEW_PRESET, "+ Add a new preset"));
      if (chosen) targetSelect.value = chosen;
      showName();

      list.textContent = "";
      const touched = presets.filter((preset) => preset.version > 0);
      if (!touched.length) list.appendChild(make("div", "None yet. Everyone has the built-in presets.", muted));
      for (const preset of touched) {
        const row = make("div", "", "padding:8px 0; border-bottom:1px solid var(--border, #334155);");
        const line = make("div", "", "display:flex; gap:6px; align-items:center; flex-wrap:wrap;");
        const text = make("span", "", "flex:1 1 200px;");
        const now = preset.changed ? "changed" : preset.built_in ? "back to the built-in version" : "deleted";
        text.append(
          make("strong", preset.name.replace(/_/g, " ")),
          make("span", ` ${now}${preset.saved_by ? ` by ${preset.saved_by}` : ""}, ${when(preset.saved_at)}`, muted)
        );
        const versions = make("div");
        const historyBtn = make("button", "History", small);
        historyBtn.addEventListener("click", () => {
          showHistory(preset, versions).catch((err) => say(String((err && err.message) || err), true));
        });
        line.append(text, historyBtn);
        if (preset.can_remove) {
          const remove = make("button", preset.built_in ? "Use built-in" : "Delete", small);
          remove.addEventListener("click", () => run(async () => {
            const question = preset.built_in
              ? `Give everyone the built-in ${preset.name} preset again?`
              : `Delete the ${preset.name} preset for everyone?`;
            if (!window.confirm(`${question} You can undo this under History.`)) return "";
            await presetRequest("DELETE", { name: preset.name, base_version: preset.version });
            return preset.built_in ? `Everyone has the built-in ${preset.name} preset again.` : `${preset.name} is deleted.`;
          }));
          line.appendChild(remove);
        }
        row.appendChild(line);
        if (preset.built_in_is_newer) {
          row.appendChild(make("div", "The site has a newer built-in version, which this one hides.", "font-size:12px; color:var(--amber, #f59e0b);"));
        }
        row.appendChild(versions);
        list.appendChild(row);
      }
    }

    publish.addEventListener("click", () => run(async () => {
      const isNew = targetSelect.value === NEW_PRESET;
      const name = isNew ? nameInput.value.trim() : targetSelect.value;
      if (!name) throw new Error("Give the new preset a name.");
      const existing = presets.find((preset) => preset.name.toLowerCase() === name.toLowerCase());
      if (isNew && existing && (existing.built_in || existing.changed)) {
        throw new Error(`There already is a preset named ${existing.name}. Pick it from the list to replace it.`);
      }
      say("Checking the setup...");
      const { warnings, ...content } = await gatherPreset(setupSelect.value);
      const notes = warnings.length ? `\n\nThe rotation has warnings:\n${warnings.slice(0, 5).join("\n")}` : "";
      const question = isNew ? `Add ${name} as a preset for everyone?` : `Replace the ${name} preset for everyone?`;
      if (!window.confirm(`${question}${notes}`)) {
        say("");
        return "";
      }
      await presetRequest("PUT", { name, base_version: existing ? existing.version : 0, ...content });
      return `${name} is now live for everyone. Pages that are already open get it when they are reloaded.`;
    }));

    for (const path of Object.keys(files).filter((p) => p.startsWith("data/run_config/custom/")).sort()) {
      setupSelect.appendChild(option(path, baseName(path).replace(/\.json$/, "")));
    }
    // The setup that is open in the simulator, if it is one of the user's own.
    const open = document.getElementById("presetConfigSelect");
    if (open && files[open.value] !== undefined) setupSelect.value = open.value;
    await run(async () => "");
    suggestTarget();
    if (!setupSelect.value) say("You have no saved setups yet. Save one in the simulator with Save Config first.", true);
  }

  // Remembers that the cloud has exactly these files. A deletion stays noted while the cloud still has the file.
  function rememberCloud(files, version) {
    const local = currentFiles();
    writeSynced({
      updated_at: version.updated_at,
      started_at: version.sync_started_at,
      files: Object.fromEntries(Object.entries(files).map(([path, content]) => [path, contentHash(content)])),
      deleted: readSynced().deleted.filter((path) => path in files && !(path in local))
    });
  }

  // Joins the cloud's files with the ones here. Returns what mergeFiles kept twice.
  async function takeCloudFiles(data) {
    let synced = readSynced();
    // The cloud saves were deleted and started again: a file missing there says nothing about the one here.
    if (synced.started_at !== data.sync_started_at) synced = { files: {}, deleted: [] };
    const local = currentFiles();
    const merged = mergeFiles(ownFiles(local), data.files, synced);
    const copies = merged.copies;
    const files = { ...Object.fromEntries(openedBuildPaths(local).map((path) => [path, local[path]])), ...merged.files };
    const paths = Object.keys(files);
    const changed = paths.length !== Object.keys(local).length || paths.some((path) => files[path] !== local[path]);
    if (changed) saveCustomFilesToStorage(files);
    rememberCloud(data.files, data);
    if (changed) await publishFiles();
    return copies;
  }

  const ACCOUNT_CHANGED = "account changed";

  async function runSync(enable) {
    const copies = [];
    let checked = false;
    let refused = null; // why the cloud did not take the files; its own are fetched all the same
    try {
      for (let round = 0; round < 10; round++) {
        if (!cloudState.signedIn || !(cloudState.syncEnabled || enable)) return false;
        if (!ownsLocalFiles()) return ACCOUNT_CHANGED;
        cloudState.checkedAt = Date.now();
        const userId = cloudState.user.id;
        const files = ownFiles(currentFiles());
        const synced = readSynced();
        const gone = Object.keys(synced.files).filter((path) => !(path in files));
        const isRemoved = (path) => synced.deleted.includes(path) || OPENED_BUILD_RE.test(path);
        // Files that are gone without having been deleted (damaged storage) come back from the cloud first.
        const lost = !gone.every(isRemoved);
        const upload = !lost && !refused && (
          enable ||
          gone.length > 0 ||
          Object.entries(files).some(([path, content]) => contentHash(content) !== synced.files[path])
        );
        if (checked && !lost && !upload) {
          if (refused) throw refused;
          setCloudStatus("synced");
          return true;
        }
        if (upload || cloudState.status !== "synced") setCloudStatus("syncing");

        const res = upload
          ? await originalFetch("/api/cloud/files", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ user_id: userId, files, base_updated_at: synced.updated_at, enable_sync: enable })
          })
          : await originalFetch(`/api/cloud/files?since=${lost ? 0 : synced.updated_at}`, { cache: "no-store" });
        if (res.status === 401) {
          cloudState.signedIn = false;
          cloudState.user = null;
          noteSignInEnded();
          setCloudStatus("idle");
          return false;
        }
        const data = await res.json().catch(() => ({}));
        if (data.account_mismatch || (data.user_id && data.user_id !== userId) || !ownsLocalFiles()) return ACCOUNT_CHANGED;
        if (data.sync_disabled || (data.sync_enabled === false && !enable)) {
          setSyncOff();
          return false;
        }
        if (!res.ok && !data.conflict) {
          const error = new Error(data.error || `HTTP ${res.status}`);
          if (!upload || checked) throw error;
          refused = error;
          continue;
        }

        cloudState.byteSize = data.byte_size;
        cloudState.maxBytes = data.max_bytes;
        if (upload && res.ok) {
          rememberCloud(files, data);
          cloudState.syncEnabled = true;
          enable = false;
        } else if (!data.unchanged) {
          copies.push(...(await takeCloudFiles(data)));
        }
        checked = true;
      }
      throw new Error("Your files keep changing on another device. Press Sync Now to try again.");
    } catch (err) {
      setCloudStatus(navigator.onLine ? "error" : "offline", String((err && err.message) || err));
      return false;
    } finally {
      if (copies.length) setTimeout(() => reportCopies(copies), 0);
    }
  }

  let syncRun = null;

  /**
   * Brings the files here and in the cloud together. Resolves to true only when the cloud has everything this browser
   * has. There is one run at a time; it also takes along what is saved while it is under way.
   */
  function syncWithCloud(enable = false) {
    syncRun = syncRun || runSync(enable)
      .finally(() => { syncRun = null; })
      .then((result) => (result === ACCOUNT_CHANGED ? handleAccountChange().then(() => false) : result));
    return syncRun;
  }

  function scheduleSync() {
    if (!cloudState.signedIn || !cloudState.syncEnabled) return;
    if (cloudState.saveTimer) clearTimeout(cloudState.saveTimer);
    cloudState.saveTimer = setTimeout(() => {
      cloudState.saveTimer = null;
      syncWithCloud();
    }, 1500);
    setCloudStatus("syncing");
  }

  async function initCloudAuthAndSync() {
    if (state.mode !== "pyodide" || cloudState.checked) return;
    cloudState.checked = true;
    try {
      const res = await originalFetch("/api/auth/me", { cache: "no-store" });
      if (!res.ok) {
        cloudState.available = false;
        return;
      }
      const contentType = res.headers.get("Content-Type") || "";
      if (!contentType.includes("application/json")) {
        cloudState.available = false;
        return;
      }
      const data = await res.json();
      cloudState.available = true;
      cloudState.oauthConfigured = Boolean(data && data.oauth_configured);
      cloudState.signedIn = Boolean(data && data.signed_in);
      cloudState.user = (data && data.user) || null;
      cloudState.syncEnabled = true;
      cloudState.expired = false;
      if (cloudState.signedIn) rememberSignedOut(false);
      else if (cloudState.oauthConfigured) noteSignInEnded();
      setCloudStatus(cloudState.signedIn ? "syncing" : "idle");
      if (cloudState.signedIn) {
        if (!(await claimLocalFiles(cloudState.user.id))) {
          cloudState.syncEnabled = false; // never upload files that may be someone else's
          setCloudStatus("error", "This browser's storage is full, so your files could not be kept apart from another account's. Sync is paused.");
          return;
        }
        await syncWithCloud();
      }
    } catch (_e) {
      cloudState.available = false;
    }
  }

  window.addEventListener("online", () => {
    if (cloudState.signedIn) syncWithCloud();
  });

  // Set header badge and core selector once DOM is ready
  window.addEventListener("DOMContentLoaded", () => {
    if (state.mode === "native") {
      updateBackendBadge("CPython [Native Multi-Process]", "badge-native");
    } else {
      const readyCount = state.workers.filter(w => w.isReady).length;
      updateBackendBadge(`Pyodide [WASM Multi-Core: ${readyCount}/${state.targetPoolSize} Cores]`, "badge-wasm");
      if (!isBuilderPage) {
        updateCoreSelectorUI();
      }
      initCloudAuthAndSync();
    }
  });

  // Another tab changed the files.
  window.addEventListener("storage", (e) => {
    if (e.key === "swtor_custom_files") noticeOtherTabs();
  });
  lastStorageSnapshot = storageSnapshot();

  // Back at this page: other tabs may have saved without it noticing, and other devices as well.
  function catchUp() {
    noticeOtherTabs();
    if (cloudState.signedIn && Date.now() - cloudState.checkedAt > 30000) syncWithCloud();
  }
  window.addEventListener("focus", catchUp);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") catchUp();
  });

})();
