"use strict";

const text = document.getElementById("text");
const file = document.getElementById("file");
const count = document.getElementById("input-count");
const clear = document.getElementById("clear-input");
if (text && count) {
  const updateCount = () => {
    const value = text.value;
    const words = value.trim() ? value.trim().split(/\s+/u).length : 0;
    count.textContent = file?.files.length
      ? "Selected upload takes precedence; its text is counted after processing."
      : `${words} words · ${Array.from(value).length} / ${count.dataset.limit} characters`;
  };
  text.addEventListener("input", updateCount);
  file?.addEventListener("change", updateCount);
  if (clear) {
    clear.hidden = false;
    clear.addEventListener("click", () => {
      text.value = "";
      if (file) file.value = "";
      updateCount();
      text.focus();
    });
  }
  updateCount();
}

const generationForm = document.getElementById("summarize-form");
const generate = document.getElementById("generate-button");
const generationStatus = document.getElementById("generation-status");
if (generationForm && generate && generationStatus) {
  const originalLabel = generate.textContent;
  generationForm.addEventListener("submit", (event) => {
    if (generate.disabled) {
      event.preventDefault();
      return;
    }
    if (!text.value.trim() && !file?.files.length) {
      event.preventDefault();
      generationStatus.hidden = false;
      generationStatus.textContent = "Paste text or choose a document first.";
      text.focus();
      return;
    }
    generate.disabled = true;
    generate.textContent = "Generating summary…";
    generationStatus.hidden = false;
    generationStatus.textContent = "Processing your document. This may take a while on the CPU.";
    generationForm.setAttribute("aria-busy", "true");
  });
  window.addEventListener("pageshow", () => {
    generate.disabled = false;
    generate.textContent = originalLabel;
    generationStatus.hidden = true;
    generationForm.removeAttribute("aria-busy");
  });
}

const exportStatus = document.getElementById("export-status");
function getExport(id) {
  const target = document.getElementById(id);
  return { target, value: JSON.parse(target.dataset.export) };
}
document.querySelectorAll("[data-copy]").forEach((button) => {
  button.hidden = false;
  button.addEventListener("click", async () => {
    const { target, value } = getExport(button.dataset.copy);
    try {
      if (!navigator.clipboard?.writeText) throw Error("Clipboard unavailable");
      await navigator.clipboard.writeText(value);
      exportStatus.textContent = "Copied to clipboard.";
    } catch {
      target.focus();
      target.select();
      exportStatus.textContent = "Text selected. Press Ctrl+C or Command+C to copy.";
    }
  });
});
document.querySelectorAll("[data-download]").forEach((button) => {
  button.hidden = false;
  button.addEventListener("click", () => {
    const { value } = getExport(button.dataset.download);
    const url = URL.createObjectURL(new Blob([value], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = button.dataset.filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    exportStatus.textContent = "TXT download requested.";
  });
});
