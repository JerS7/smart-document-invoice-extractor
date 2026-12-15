/**
 * Smart Document & Invoice Extractor - Frontend Application (Vanilla JS)
 */

(() => {
  "use strict";

  // --- Application State ---
  const state = {
    documents: [],
    selectedId: null,
    selectedDetail: null,
    searchQuery: "",
    typeFilter: "",
    isUploading: false,
    pendingDeleteId: null,
    showRawJson: false,
    showRawText: false,
  };

  // --- DOM Elements ---
  const el = {
    aiStatusBadge: document.getElementById("aiStatusBadge"),
    aiStatusText: document.getElementById("aiStatusText"),

    dropZone: document.getElementById("dropZone"),
    fileInput: document.getElementById("fileInput"),
    uploadIdleState: document.getElementById("uploadIdleState"),
    uploadLoadingState: document.getElementById("uploadLoadingState"),
    uploadProgressLabel: document.getElementById("uploadProgressLabel"),
    samplesList: document.getElementById("samplesList"),

    statTotalDocs: document.getElementById("statTotalDocs"),
    statFinancialDocs: document.getElementById("statFinancialDocs"),
    statTotalItems: document.getElementById("statTotalItems"),
    statDbBackend: document.getElementById("statDbBackend"),

    historyCountLabel: document.getElementById("historyCountLabel"),
    searchInput: document.getElementById("searchInput"),
    typeFilterSelect: document.getElementById("typeFilterSelect"),
    documentList: document.getElementById("documentList"),
    exportCsvBtn: document.getElementById("exportCsvBtn"),
    exportXlsxBtn: document.getElementById("exportXlsxBtn"),

    detailEmptyState: document.getElementById("detailEmptyState"),
    detailContent: document.getElementById("detailContent"),
    detailDocTypeBadge: document.getElementById("detailDocTypeBadge"),
    detailModeBadge: document.getElementById("detailModeBadge"),
    detailFileTypeBadge: document.getElementById("detailFileTypeBadge"),
    detailVendorTitle: document.getElementById("detailVendorTitle"),
    detailMetaSub: document.getElementById("detailMetaSub"),
    detailExportXlsxBtn: document.getElementById("detailExportXlsxBtn"),
    detailExportCsvBtn: document.getElementById("detailExportCsvBtn"),
    detailDeleteBtn: document.getElementById("detailDeleteBtn"),

    metaVendor: document.getElementById("metaVendor"),
    metaDate: document.getElementById("metaDate"),
    metaCurrency: document.getElementById("metaCurrency"),
    metaTotalAmount: document.getElementById("metaTotalAmount"),
    detailSummary: document.getElementById("detailSummary"),

    lineItemsCountBadge: document.getElementById("lineItemsCountBadge"),
    lineItemsTableWrap: document.getElementById("lineItemsTableWrap"),
    lineItemsTbody: document.getElementById("lineItemsTbody"),
    tableFooterTotal: document.getElementById("tableFooterTotal"),
    noLineItemsNote: document.getElementById("noLineItemsNote"),

    toggleJsonBtn: document.getElementById("toggleJsonBtn"),
    toggleRawTextBtn: document.getElementById("toggleRawTextBtn"),
    copyJsonBtn: document.getElementById("copyJsonBtn"),
    rawJsonDrawer: document.getElementById("rawJsonDrawer"),
    rawJsonPre: document.getElementById("rawJsonPre"),
    detailModelName: document.getElementById("detailModelName"),
    rawTextDrawer: document.getElementById("rawTextDrawer"),
    rawTextPre: document.getElementById("rawTextPre"),

    deleteModal: document.getElementById("deleteModal"),
    cancelDeleteBtn: document.getElementById("cancelDeleteBtn"),
    confirmDeleteBtn: document.getElementById("confirmDeleteBtn"),
    toastContainer: document.getElementById("toastContainer"),
  };

  // --- Formatting Helpers ---
  function escapeHtml(value) {
    const str = String(value ?? "");
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function formatMoney(amount, currency = "USD") {
    const num = Number(amount || 0);
    const code = String(currency || "USD").toUpperCase();
    try {
      return new Intl.NumberFormat(code === "IDR" ? "id-ID" : "en-US", {
        style: "currency",
        currency: code,
        minimumFractionDigits: code === "IDR" ? 0 : 2,
        maximumFractionDigits: 2,
      }).format(num);
    } catch {
      return `${code} ${num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }
  }

  function formatDateTime(isoString) {
    if (!isoString) return "-";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return isoString;
    return d.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function getBadgeClass(docType) {
    switch ((docType || "").toLowerCase()) {
      case "invoice":
        return "badge-invoice";
      case "receipt":
        return "badge-receipt";
      case "contract":
        return "badge-contract";
      default:
        return "badge-general";
    }
  }

  function showToast(message, type = "success") {
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    el.toastContainer.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 3800);
  }

  // --- API Helpers ---
  async function apiRequest(url, options = {}) {
    const response = await fetch(url, options);
    if (!response.ok) {
      let errMessage = `Request failed (${response.status})`;
      try {
        const errBody = await response.json();
        if (errBody && errBody.detail) {
          errMessage = errBody.detail;
        }
      } catch {
        // Ignore JSON parse failure
      }
      throw new Error(errMessage);
    }
    return response.json();
  }

  // --- Health & Samples ---
  async function loadHealthStatus() {
    try {
      const health = await apiRequest("/api/health");
      el.statDbBackend.textContent =
        health.database_backend === "postgresql" ? "PostgreSQL" : "SQLite";

      el.aiStatusBadge.classList.remove("status-loading", "status-live", "status-mock");
      if (health.ai_mode === "openrouter") {
        el.aiStatusBadge.classList.add("status-live");
        el.aiStatusText.textContent = `OpenRouter Live • ${health.configured_model}`;
      } else {
        el.aiStatusBadge.classList.add("status-mock");
        el.aiStatusText.textContent = "Mock / Heuristic Mode (No API Key)";
      }
    } catch {
      el.aiStatusText.textContent = "API Offline";
    }
  }

  async function loadSampleFiles() {
    try {
      const samples = await apiRequest("/api/documents/samples");
      if (!samples.length) {
        el.samplesList.innerHTML = `<p class="muted-text">No sample documents bundled.</p>`;
        return;
      }

      el.samplesList.innerHTML = samples
        .map(
          (s) => `
          <div class="sample-item">
            <div class="sample-info">
              <p class="sample-title" title="${escapeHtml(s.label)}">${escapeHtml(s.label)}</p>
              <p class="sample-desc" title="${escapeHtml(s.description)}">${escapeHtml(s.description)}</p>
            </div>
            <div class="sample-actions">
              <a
                href="/api/documents/samples/${encodeURIComponent(s.filename)}/download"
                class="btn btn-ghost btn-sm"
                title="Download raw ${escapeHtml(s.file_type.toUpperCase())} file"
              >
                Download
              </a>
              <button
                type="button"
                class="btn btn-outline btn-sm js-run-sample"
                data-sample="${escapeHtml(s.filename)}"
              >
                Extract
              </button>
            </div>
          </div>
        `
        )
        .join("");

      el.samplesList.querySelectorAll(".js-run-sample").forEach((btn) => {
        btn.addEventListener("click", () => runSampleExtraction(btn.dataset.sample));
      });
    } catch {
      el.samplesList.innerHTML = `<p class="muted-text">Could not load samples.</p>`;
    }
  }

  // --- Upload & Sample Extraction ---
  function setUploadingState(isUploading, labelText = "Extracting text & analyzing with AI...") {
    state.isUploading = isUploading;
    el.uploadProgressLabel.textContent = labelText;
    el.uploadIdleState.classList.toggle("hidden", isUploading);
    el.uploadLoadingState.classList.toggle("hidden", !isUploading);
    el.samplesList.querySelectorAll("button").forEach((b) => {
      b.disabled = isUploading;
    });
  }

  async function handleFileUpload(file) {
    if (!file || state.isUploading) return;

    const ext = file.name.split(".").pop()?.toLowerCase();
    if (!["pdf", "txt"].includes(ext)) {
      showToast("Unsupported format. Please upload a .pdf or .txt file.", "error");
      return;
    }

    setUploadingState(true, `Processing "${file.name}"...`);
    try {
      const formData = new FormData();
      formData.append("file", file);

      const created = await apiRequest("/api/documents/upload", {
        method: "POST",
        body: formData,
      });

      showToast(`Extracted "${created.vendor_or_sender}" (${created.document_type})`);
      state.selectedId = created.id;
      state.selectedDetail = created;
      await loadDocumentHistory(false);
      renderSelectedDetail(created);
    } catch (err) {
      showToast(err.message || "Failed to process document.", "error");
    } finally {
      setUploadingState(false);
      el.fileInput.value = "";
    }
  }

  async function runSampleExtraction(sampleFilename) {
    if (!sampleFilename || state.isUploading) return;
    setUploadingState(true, `Running AI extraction on "${sampleFilename}"...`);
    try {
      const created = await apiRequest(
        `/api/documents/samples/${encodeURIComponent(sampleFilename)}/process`,
        { method: "POST" }
      );
      showToast(`Sample extracted: ${created.vendor_or_sender}`);
      state.selectedId = created.id;
      state.selectedDetail = created;
      await loadDocumentHistory(false);
      renderSelectedDetail(created);
    } catch (err) {
      showToast(err.message || "Sample extraction failed.", "error");
    } finally {
      setUploadingState(false);
    }
  }

  // --- History List & Metrics ---
  async function loadDocumentHistory(autoSelectFirst = true) {
    const params = new URLSearchParams();
    if (state.searchQuery.trim()) {
      params.set("search", state.searchQuery.trim());
    }
    if (state.typeFilter) {
      params.set("document_type", state.typeFilter);
    }

    try {
      const data = await apiRequest(`/api/documents?${params.toString()}`);
      state.documents = data.items || [];
      renderHistoryList(data.total);
      updateOverviewStats(state.documents);

      if (state.documents.length === 0) {
        if (!state.searchQuery && !state.typeFilter) {
          clearDetailView();
        }
        return;
      }

      const stillExists = state.documents.some((d) => d.id === state.selectedId);
      if (autoSelectFirst && (!state.selectedId || !stillExists)) {
        await selectDocument(state.documents[0].id);
      } else if (stillExists) {
        highlightActiveCard();
      }
    } catch (err) {
      showToast(err.message || "Failed to load document history.", "error");
    }
  }

  function updateOverviewStats(docs) {
    el.statTotalDocs.textContent = String(docs.length);
    const financialCount = docs.filter((d) =>
      ["Invoice", "Receipt"].includes(d.document_type)
    ).length;
    el.statFinancialDocs.textContent = String(financialCount);

    const itemsSum = docs.reduce((acc, d) => acc + Number(d.line_items_count || 0), 0);
    el.statTotalItems.textContent = String(itemsSum);
  }

  function renderHistoryList(totalCount) {
    el.historyCountLabel.textContent = `${totalCount} document${totalCount === 1 ? "" : "s"} found`;
    el.exportCsvBtn.disabled = totalCount === 0;
    el.exportXlsxBtn.disabled = totalCount === 0;

    if (!state.documents.length) {
      const isFiltered = Boolean(state.searchQuery.trim() || state.typeFilter);
      el.documentList.innerHTML = `
        <div class="empty-state">
          <p class="empty-title">${isFiltered ? "No matching documents" : "No documents processed yet"}</p>
          <p class="empty-desc">${
            isFiltered
              ? "Try adjusting your search keywords or document type filter."
              : "Upload a PDF/TXT file above or click Extract on a sample document."
          }</p>
        </div>
      `;
      return;
    }

    el.documentList.innerHTML = state.documents
      .map((doc) => {
        const isActive = doc.id === state.selectedId;
        const badgeCls = getBadgeClass(doc.document_type);
        const displayDate = doc.document_date || formatDateTime(doc.created_at);
        return `
          <button
            type="button"
            class="doc-item ${isActive ? "active" : ""}"
            data-id="${doc.id}"
            role="listitem"
          >
            <div class="doc-item-top">
              <span class="badge ${badgeCls}">${escapeHtml(doc.document_type)}</span>
              <span class="doc-item-amount">${escapeHtml(formatMoney(doc.total_amount, doc.currency))}</span>
            </div>
            <p class="doc-item-vendor">${escapeHtml(doc.vendor_or_sender)}</p>
            <div class="doc-item-meta">
              <span class="doc-item-filename" title="${escapeHtml(doc.filename)}">${escapeHtml(doc.filename)}</span>
              <span>${escapeHtml(displayDate)}</span>
            </div>
          </button>
        `;
      })
      .join("");

    el.documentList.querySelectorAll(".doc-item").forEach((card) => {
      card.addEventListener("click", () => {
        const id = Number(card.dataset.id);
        selectDocument(id);
      });
    });
  }

  function highlightActiveCard() {
    el.documentList.querySelectorAll(".doc-item").forEach((card) => {
      card.classList.toggle("active", Number(card.dataset.id) === state.selectedId);
    });
  }

  // --- Detail View ---
  async function selectDocument(docId) {
    state.selectedId = docId;
    highlightActiveCard();
    try {
      const detail = await apiRequest(`/api/documents/${docId}`);
      state.selectedDetail = detail;
      renderSelectedDetail(detail);
    } catch (err) {
      showToast(err.message || "Could not load document detail.", "error");
    }
  }

  function clearDetailView() {
    state.selectedId = null;
    state.selectedDetail = null;
    el.detailContent.classList.add("hidden");
    el.detailEmptyState.classList.remove("hidden");
  }

  function renderSelectedDetail(doc) {
    el.detailEmptyState.classList.add("hidden");
    el.detailContent.classList.remove("hidden");

    el.detailDocTypeBadge.className = `badge ${getBadgeClass(doc.document_type)}`;
    el.detailDocTypeBadge.textContent = doc.document_type;

    el.detailModeBadge.textContent =
      doc.extraction_mode === "openrouter" ? "OpenRouter AI" : "Mock Fallback";
    el.detailFileTypeBadge.textContent = (doc.file_type || "txt").toUpperCase();

    el.detailVendorTitle.textContent = doc.vendor_or_sender;
    el.detailMetaSub.textContent = `${doc.filename} • Processed ${formatDateTime(doc.created_at)}`;

    el.metaVendor.textContent = doc.vendor_or_sender;
    el.metaDate.textContent = doc.document_date || "Not specified";
    el.metaCurrency.textContent = doc.currency;
    el.metaTotalAmount.textContent = formatMoney(doc.total_amount, doc.currency);

    el.detailSummary.textContent = doc.summary;

    // Render Line Items Table
    const items = Array.isArray(doc.line_items) ? doc.line_items : [];
    el.lineItemsCountBadge.textContent = `${items.length} item${items.length === 1 ? "" : "s"}`;

    if (items.length === 0) {
      el.lineItemsTableWrap.classList.add("hidden");
      el.noLineItemsNote.classList.remove("hidden");
    } else {
      el.lineItemsTableWrap.classList.remove("hidden");
      el.noLineItemsNote.classList.add("hidden");

      el.lineItemsTbody.innerHTML = items
        .map((item, idx) => {
          const qty = Number(item.qty ?? 1);
          const unitPrice = Number(item.unit_price ?? 0);
          const lineTotal = Number(item.line_total ?? qty * unitPrice);
          return `
            <tr>
              <td class="col-num">${idx + 1}</td>
              <td>${escapeHtml(item.description)}</td>
              <td class="col-right">${escapeHtml(qty)}</td>
              <td class="col-right">${escapeHtml(formatMoney(unitPrice, doc.currency))}</td>
              <td class="col-right"><strong>${escapeHtml(formatMoney(lineTotal, doc.currency))}</strong></td>
            </tr>
          `;
        })
        .join("");

      el.tableFooterTotal.textContent = formatMoney(doc.total_amount, doc.currency);
    }

    // Populate Raw JSON & Raw Text Drawers
    el.detailModelName.textContent = doc.ai_model || doc.extraction_mode;
    el.rawJsonPre.textContent = JSON.stringify(doc.raw_json, null, 2);
    el.rawTextPre.textContent = doc.raw_text || "";
    syncDrawerVisibility();
  }

  function syncDrawerVisibility() {
    el.rawJsonDrawer.classList.toggle("hidden", !state.showRawJson);
    el.copyJsonBtn.classList.toggle("hidden", !state.showRawJson);
    el.toggleJsonBtn.setAttribute("aria-expanded", String(state.showRawJson));
    el.toggleJsonBtn.innerHTML = state.showRawJson
      ? `<span>{ }</span> Hide Raw JSON`
      : `<span>{ }</span> Show Raw JSON`;

    el.rawTextDrawer.classList.toggle("hidden", !state.showRawText);
    el.toggleRawTextBtn.setAttribute("aria-expanded", String(state.showRawText));
    el.toggleRawTextBtn.textContent = state.showRawText
      ? "Hide Extracted Source Text"
      : "Show Extracted Source Text";
  }

  // --- Export & Delete Actions ---
  function triggerExport(format, singleDocId = null) {
    const params = new URLSearchParams();
    if (singleDocId) {
      params.set("document_id", String(singleDocId));
    } else {
      if (state.searchQuery.trim()) params.set("search", state.searchQuery.trim());
      if (state.typeFilter) params.set("document_type", state.typeFilter);
    }
    const queryStr = params.toString();
    const url = `/api/documents/export/${format}${queryStr ? `?${queryStr}` : ""}`;
    window.location.href = url;
    showToast(`Downloading ${format.toUpperCase()} export...`);
  }

  function openDeleteModal(docId) {
    state.pendingDeleteId = docId;
    el.deleteModal.classList.remove("hidden");
  }

  function closeDeleteModal() {
    state.pendingDeleteId = null;
    el.deleteModal.classList.add("hidden");
  }

  async function confirmDeleteDocument() {
    const id = state.pendingDeleteId;
    if (!id) return;
    try {
      await apiRequest(`/api/documents/${id}`, { method: "DELETE" });
      showToast("Document record deleted.");
      closeDeleteModal();
      if (state.selectedId === id) {
        clearDetailView();
      }
      await loadDocumentHistory(true);
    } catch (err) {
      showToast(err.message || "Failed to delete document.", "error");
    }
  }

  // --- Event Listeners ---
  function bindEvents() {
    // Drag & drop + click upload
    el.dropZone.addEventListener("click", () => {
      if (!state.isUploading) el.fileInput.click();
    });

    el.dropZone.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && !state.isUploading) {
        e.preventDefault();
        el.fileInput.click();
      }
    });

    el.fileInput.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) handleFileUpload(file);
    });

    ["dragenter", "dragover"].forEach((evtName) => {
      el.dropZone.addEventListener(evtName, (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!state.isUploading) el.dropZone.classList.add("drag-over");
      });
    });

    ["dragleave", "drop"].forEach((evtName) => {
      el.dropZone.addEventListener(evtName, (e) => {
        e.preventDefault();
        e.stopPropagation();
        el.dropZone.classList.remove("drag-over");
      });
    });

    el.dropZone.addEventListener("drop", (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (file) handleFileUpload(file);
    });

    // Debounced search & filter
    let searchTimer = null;
    el.searchInput.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.searchQuery = el.searchInput.value;
        loadDocumentHistory(false);
      }, 240);
    });

    el.typeFilterSelect.addEventListener("change", () => {
      state.typeFilter = el.typeFilterSelect.value;
      loadDocumentHistory(false);
    });

    // Bulk Exports
    el.exportCsvBtn.addEventListener("click", () => triggerExport("csv"));
    el.exportXlsxBtn.addEventListener("click", () => triggerExport("xlsx"));

    // Single Document Actions
    el.detailExportCsvBtn.addEventListener("click", () => {
      if (state.selectedId) triggerExport("csv", state.selectedId);
    });
    el.detailExportXlsxBtn.addEventListener("click", () => {
      if (state.selectedId) triggerExport("xlsx", state.selectedId);
    });
    el.detailDeleteBtn.addEventListener("click", () => {
      if (state.selectedId) openDeleteModal(state.selectedId);
    });

    // Raw JSON & Source Text Toggles
    el.toggleJsonBtn.addEventListener("click", () => {
      state.showRawJson = !state.showRawJson;
      syncDrawerVisibility();
    });

    el.toggleRawTextBtn.addEventListener("click", () => {
      state.showRawText = !state.showRawText;
      syncDrawerVisibility();
    });

    el.copyJsonBtn.addEventListener("click", async () => {
      if (!state.selectedDetail) return;
      try {
        await navigator.clipboard.writeText(
          JSON.stringify(state.selectedDetail.raw_json, null, 2)
        );
        showToast("Raw JSON copied to clipboard!");
      } catch {
        showToast("Could not copy to clipboard.", "error");
      }
    });

    // Delete Modal
    el.cancelDeleteBtn.addEventListener("click", closeDeleteModal);
    el.confirmDeleteBtn.addEventListener("click", confirmDeleteDocument);
    el.deleteModal.addEventListener("click", (e) => {
      if (e.target === el.deleteModal) closeDeleteModal();
    });
  }

  // --- Initialization ---
  async function init() {
    bindEvents();
    await Promise.all([
      loadHealthStatus(),
      loadSampleFiles(),
      loadDocumentHistory(true),
    ]);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
