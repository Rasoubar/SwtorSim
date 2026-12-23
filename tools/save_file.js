/**
 * Saving a file whose name may be taken, shared by the simulator and the Rotation Builder.
 * The server answers 409 with `exists` instead of replacing a file; the user then decides.
 */
(function (global) {
  "use strict";

  /** Resolves to "keep" (save under `freeName`), "replace" or null (cancelled). */
  function askAboutExisting(name, freeName) {
    return new Promise((resolve) => {
      const dialog = document.createElement("dialog");
      dialog.style.cssText = "max-width:440px; padding:18px; border-radius:8px; font-size:13px; line-height:1.5;"
        + "border:1px solid var(--border, #334155); background:var(--bg-panel, #0f172a); color:var(--text-main, #f1f5f9);";
      const text = document.createElement("p");
      text.style.cssText = "margin:0 0 14px; overflow-wrap:anywhere;";
      text.textContent = `You already have a different file named ${name}. Keep both, or replace yours? A replaced file cannot be brought back.`;
      const buttons = document.createElement("div");
      buttons.style.cssText = "display:flex; flex-wrap:wrap; gap:8px; justify-content:flex-end;";
      let answer = null;
      for (const [label, value] of [["Cancel", null], ["Replace mine", "replace"], [`Keep both (save as ${freeName})`, "keep"]]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.style.cssText = "padding:6px 12px; border-radius:4px; font-size:12px; cursor:pointer; overflow-wrap:anywhere;"
          + "border:1px solid var(--border, #334155); background:var(--bg-input, #1e293b); color:inherit;";
        button.addEventListener("click", () => {
          answer = value;
          dialog.close();
        });
        if (value === "keep") button.autofocus = true;
        buttons.append(button);
      }
      dialog.append(text, buttons);
      dialog.addEventListener("close", () => {
        dialog.remove();
        resolve(answer);
      });
      document.body.append(dialog);
      dialog.showModal();
    });
  }

  /** Posts a save or import. Returns { res, data }, or null when the user cancelled. */
  async function saveFile(url, body) {
    for (let onConflict = body.on_conflict; ; ) {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...body, on_conflict: onConflict })
      });
      const data = await res.json();
      if (res.status !== 409 || !data.exists) return { res, data };
      onConflict = await askAboutExisting(data.filename, data.free_filename);
      if (!onConflict) return null;
    }
  }

  global.saveFile = saveFile;
})(window);
