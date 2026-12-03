(() => {
  const STORAGE_KEY = "nalar_chat_sessions_v3";

  const STARTERS = [
    {
      mode: "natural",
      tag: "NGOBROL SANTAI",
      title: "Halo Nalar! Lagi butuh ide project web keren buat portofolio mahasiswa, bantu brainstorm dong.",
    },
    {
      mode: "gambar",
      tag: "BUAT GAMBAR AI",
      title: "Buatkan gambar meja kerja developer minimalis modern di malam hari dengan lampu meja hangat.",
    },
    {
      mode: "soal",
      tag: "BEDAH SOAL",
      title: "Selesaikan persamaan kuadrat 2x² - 7x + 3 = 0 lengkap dengan langkah-langkahnya.",
    },
    {
      mode: "kode",
      tag: "CODING",
      title: "Buatkan fungsi Python sederhana untuk menghitung rata-rata nilai dan menentukan grade A-E.",
    },
  ];

  // State
  let sessions = loadSessions();
  let activeSessionId = null;
  let currentMode = "natural";
  let isStreaming = false;
  let abortController = null;
  let pendingImage = null;

  // DOM
  const landingView = document.getElementById("landing-view");
  const workspaceView = document.getElementById("workspace-view");
  const landingStatus = document.getElementById("landing-status");
  const wsStatusDot = document.getElementById("ws-status-dot");
  const wsStatusText = document.getElementById("ws-status-text");

  const sidebar = document.getElementById("sidebar");
  const openSidebarBtn = document.getElementById("open-sidebar");
  const closeSidebarBtn = document.getElementById("close-sidebar");

  const historyList = document.getElementById("history-list");
  const newChatBtn = document.getElementById("new-chat-btn");
  const clearAllBtn = document.getElementById("clear-all-btn");
  const exportChatBtn = document.getElementById("export-chat-btn");

  const wsSessionTitle = document.getElementById("ws-session-title");
  const chatScroll = document.getElementById("chat-scroll");
  const chatMessages = document.getElementById("chat-messages");
  const chatForm = document.getElementById("chat-form");
  const chatInput = document.getElementById("chat-input");
  const modeSelect = document.getElementById("mode-select");
  const sendBtn = document.getElementById("send-btn");

  const attachBtn = document.getElementById("attach-btn");
  const imageInput = document.getElementById("image-input");
  const imagePreviewBar = document.getElementById("image-preview-bar");
  const imagePreviewThumb = document.getElementById("image-preview-thumb");
  const imagePreviewName = document.getElementById("image-preview-name");
  const removeImageBtn = document.getElementById("remove-image-btn");

  checkHealth();
  bindEvents();

  function loadSessions() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  }

  function saveSessions() {
    const sanitized = sessions.map((s) => ({
      ...s,
      messages: s.messages.map((m) => ({
        role: m.role,
        text: m.text,
        hasImage: Boolean(m.hasImage || m.imageDataUrl),
        generatedImageUrl: m.generatedImageUrl || null,
        imageBadge: m.imageBadge || null,
      })),
    }));
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(sanitized));
    } catch {
      // Abaikan jika kapasitas penyimpanan penuh
    }
  }

  function getActiveSession() {
    return sessions.find((s) => s.id === activeSessionId) || null;
  }

  async function checkHealth() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      if (data.status === "online" && data.api_configured) {
        landingStatus.textContent = "Online · Siap";
        wsStatusDot.className = "status-dot ok";
        wsStatusText.textContent = `Online (${data.model})`;
      } else {
        landingStatus.textContent = "API Key belum diisi";
        wsStatusDot.className = "status-dot warn";
        wsStatusText.textContent = "API Key belum diatur";
      }
    } catch {
      landingStatus.textContent = "Server offline";
      wsStatusDot.className = "status-dot err";
      wsStatusText.textContent = "Tidak terhubung";
    }
  }

  function bindEvents() {
    document.querySelectorAll("[data-open-workspace]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-open-workspace") || "natural";
        openWorkspace(mode);
      });
    });

    document.getElementById("back-to-landing").addEventListener("click", showLanding);
    document.getElementById("back-to-landing-top").addEventListener("click", showLanding);

    openSidebarBtn.addEventListener("click", () => sidebar.classList.add("open"));
    closeSidebarBtn.addEventListener("click", () => sidebar.classList.remove("open"));

    newChatBtn.addEventListener("click", () => {
      stopStreaming();
      createNewSession(currentMode);
      sidebar.classList.remove("open");
    });

    clearAllBtn.addEventListener("click", () => {
      if (!sessions.length) return;
      stopStreaming();
      sessions = [];
      activeSessionId = null;
      createNewSession(currentMode);
    });

    exportChatBtn.addEventListener("click", exportActiveSession);

    modeSelect.addEventListener("change", () => {
      setMode(modeSelect.value);
    });

    attachBtn.addEventListener("click", () => imageInput.click());
    imageInput.addEventListener("change", handleImageSelected);
    removeImageBtn.addEventListener("click", clearPendingImage);

    chatInput.addEventListener("input", () => {
      chatInput.style.height = "auto";
      chatInput.style.height = Math.min(chatInput.scrollHeight, 180) + "px";
    });

    chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (!isStreaming) {
          chatForm.requestSubmit();
        }
      }
    });

    chatForm.addEventListener("submit", (e) => {
      e.preventDefault();
      if (isStreaming) {
        stopStreaming();
        return;
      }
      sendMessage();
    });
  }

  function handleImageSelected(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) {
      alert("Ukuran gambar maksimal 8 MB.");
      imageInput.value = "";
      return;
    }

    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = reader.result;
      const base64 = dataUrl.split(",")[1];
      pendingImage = {
        mimeType: file.type || "image/png",
        data: base64,
        dataUrl,
        name: file.name,
      };
      imagePreviewThumb.src = dataUrl;
      imagePreviewName.textContent = file.name;
      imagePreviewBar.classList.remove("hidden");
    };
    reader.readAsDataURL(file);
  }

  function clearPendingImage() {
    pendingImage = null;
    imageInput.value = "";
    imagePreviewBar.classList.add("hidden");
    imagePreviewThumb.src = "";
  }

  function showLanding() {
    workspaceView.classList.remove("active");
    landingView.classList.add("active");
    sidebar.classList.remove("open");
    window.scrollTo({ top: 0 });
  }

  function openWorkspace(mode = "natural") {
    landingView.classList.remove("active");
    workspaceView.classList.add("active");
    setMode(mode);

    if (!activeSessionId) {
      if (sessions.length > 0) {
        activeSessionId = sessions[0].id;
      } else {
        createNewSession(mode);
      }
    }

    renderHistory();
    renderMessages();
    chatInput.focus();
  }

  function setMode(mode) {
    const valid = ["natural", "soal", "kode", "gambar", "upscale"];
    currentMode = valid.includes(mode) ? mode : "natural";
    modeSelect.value = currentMode;

    const session = getActiveSession();
    if (session) {
      session.mode = currentMode;
      saveSessions();
    }
  }

  function createNewSession(mode = "natural") {
    const id = "chat_" + Date.now();
    const newSession = {
      id,
      title: "Obrolan Baru",
      mode,
      messages: [],
      createdAt: new Date().toISOString(),
    };
    sessions.unshift(newSession);
    activeSessionId = id;
    saveSessions();
    setMode(mode);
    renderHistory();
    renderMessages();
    chatInput.focus();
  }

  function deleteSession(id, event) {
    event.stopPropagation();
    if (activeSessionId === id) stopStreaming();
    sessions = sessions.filter((s) => s.id !== id);
    if (activeSessionId === id) {
      activeSessionId = sessions.length > 0 ? sessions[0].id : null;
      if (!activeSessionId) {
        createNewSession(currentMode);
        return;
      }
    }
    saveSessions();
    renderHistory();
    renderMessages();
  }

  function renderHistory() {
    historyList.innerHTML = "";
    sessions.forEach((s) => {
      const li = document.createElement("li");
      li.className = "history-item" + (s.id === activeSessionId ? " active" : "");
      li.addEventListener("click", () => {
        stopStreaming();
        activeSessionId = s.id;
        setMode(s.mode || "natural");
        renderHistory();
        renderMessages();
        sidebar.classList.remove("open");
      });

      const titleSpan = document.createElement("span");
      titleSpan.className = "history-title";
      titleSpan.textContent = s.title;

      const delBtn = document.createElement("button");
      delBtn.className = "history-del";
      delBtn.textContent = "×";
      delBtn.title = "Hapus obrolan";
      delBtn.addEventListener("click", (e) => deleteSession(s.id, e));

      li.appendChild(titleSpan);
      li.appendChild(delBtn);
      historyList.appendChild(li);
    });
  }

  function renderMessages() {
    const session = getActiveSession();
    chatMessages.innerHTML = "";
    if (!session) return;

    wsSessionTitle.textContent = session.title;

    if (session.messages.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML = `
        <h3>Halo, mau ngobrolin atau bikin apa hari ini?</h3>
        <p>Tanya pakai bahasa santai, tempel soal tugas, buat gambar AI, atau unggah foto untuk diperbesar ke <strong>4K</strong>.</p>
        <div class="starter-grid"></div>
      `;
      const grid = empty.querySelector(".starter-grid");
      STARTERS.forEach((item) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "starter-btn";
        btn.innerHTML = `<span>${escapeHtml(item.tag)}</span><strong>${escapeHtml(item.title)}</strong>`;
        btn.addEventListener("click", () => {
          setMode(item.mode);
          chatInput.value = item.title;
          sendMessage();
        });
        grid.appendChild(btn);
      });
      chatMessages.appendChild(empty);
      return;
    }

    session.messages.forEach((msg, index) => {
      const isLastAi = msg.role === "model" && index === session.messages.length - 1;
      chatMessages.appendChild(createMessageNode(msg, isLastAi));
    });

    scrollToBottom();
  }

  function createMessageNode(msg, showRegenerate = false) {
    const row = document.createElement("div");

    if (msg.role === "user") {
      row.className = "msg-row is-user";
      const bubble = document.createElement("div");
      bubble.className = "user-bubble";

      if (msg.imageDataUrl) {
        const img = document.createElement("img");
        img.src = msg.imageDataUrl;
        img.alt = "Lampiran gambar";
        img.className = "msg-image";
        bubble.appendChild(img);
      } else if (msg.hasImage) {
        const note = document.createElement("div");
        note.style.cssText = "font-size:12px;color:#5C5B57;margin-bottom:4px;font-family:var(--font-mono);";
        note.textContent = "[Lampiran Gambar]";
        bubble.appendChild(note);
      }

      const txt = document.createElement("div");
      txt.innerHTML = escapeHtml(msg.text || "").replace(/\n/g, "<br>");
      bubble.appendChild(txt);
      row.appendChild(bubble);
      return row;
    }

    if (msg.role === "error") {
      row.className = "msg-row";
      const box = document.createElement("div");
      box.className = "msg-error-box";
      box.textContent = msg.text;
      row.appendChild(box);
      return row;
    }

    row.className = "msg-row is-ai";

    const avatar = document.createElement("div");
    avatar.className = "ai-avatar";
    avatar.textContent = "N";

    const content = document.createElement("div");
    content.className = "ai-content";

    const body = document.createElement("div");
    body.className = "msg-body";
    body.innerHTML = renderMarkdown(msg.text || "");
    enhanceCodeBlocks(body);
    content.appendChild(body);

    if (msg.generatedImageUrl) {
      const card = document.createElement("div");
      card.className = "gen-image-card";

      const img = document.createElement("img");
      img.src = msg.generatedImageUrl;
      img.alt = "Gambar hasil Nalar";
      img.loading = "lazy";

      const bar = document.createElement("div");
      bar.className = "gen-image-bar";

      const badge = document.createElement("span");
      badge.className = "gen-image-badge";
      badge.textContent = msg.imageBadge || "PNG · Siap Unduh";

      const dl = document.createElement("a");
      dl.href = msg.generatedImageUrl;
      dl.download = `nalar-${Date.now()}.png`;
      dl.className = "download-img-btn";
      dl.textContent = "Unduh PNG";

      bar.appendChild(badge);
      bar.appendChild(dl);
      card.appendChild(img);
      card.appendChild(bar);
      content.appendChild(card);
    }

    const actions = document.createElement("div");
    actions.className = "msg-actions";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "action-btn";
    copyBtn.textContent = "Salin";
    copyBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(msg.text || "");
      copyBtn.textContent = "Tersalin";
      setTimeout(() => (copyBtn.textContent = "Salin"), 1500);
    });
    actions.appendChild(copyBtn);

    if (showRegenerate && !msg.generatedImageUrl) {
      const regenBtn = document.createElement("button");
      regenBtn.type = "button";
      regenBtn.className = "action-btn";
      regenBtn.textContent = "Ulangi Jawaban";
      regenBtn.addEventListener("click", regenerateLastResponse);
      actions.appendChild(regenBtn);
    }

    content.appendChild(actions);
    row.appendChild(avatar);
    row.appendChild(content);
    return row;
  }

  function detectImageIntent(text, hasImage) {
    if (currentMode === "upscale") return "upscale";
    if (currentMode === "gambar") return "generate";

    const lower = text.toLowerCase();
    if (hasImage && /(upscale|4k|perbesar|tingkatkan resolusi|hd kan|jernihkan)/i.test(lower)) {
      return "upscale";
    }
    if (/(buatkan gambar|buat gambar|generate gambar|bikin gambar|bikinin gambar|gambarkan|ilustrasi|create image|generate image)/i.test(lower)) {
      return "generate";
    }
    return null;
  }

  async function sendMessage(overridePrompt = null) {
    const text = (overridePrompt !== null ? overridePrompt : chatInput.value).trim();
    const attachedImg = pendingImage ? { ...pendingImage } : null;

    if (!text && !attachedImg) return;

    let session = getActiveSession();
    if (!session) {
      createNewSession(currentMode);
      session = getActiveSession();
    }

    const imageAction = detectImageIntent(text, Boolean(attachedImg));
    const displayPrompt =
      text ||
      (imageAction === "upscale"
        ? "Perbesar gambar ini ke resolusi 4K."
        : "Tolong bantu jelaskan gambar ini.");

    if (session.messages.length === 0) {
      session.title = displayPrompt.length > 40 ? displayPrompt.slice(0, 40) + "..." : displayPrompt;
      wsSessionTitle.textContent = session.title;
      renderHistory();
    }

    const historyPayload = session.messages
      .filter((m) => m.role === "user" || m.role === "model")
      .map((m) => ({ role: m.role, text: m.text }));

    session.messages.push({
      role: "user",
      text: displayPrompt,
      imageDataUrl: attachedImg ? attachedImg.dataUrl : null,
      hasImage: Boolean(attachedImg),
    });
    saveSessions();

    if (overridePrompt === null) {
      chatInput.value = "";
      chatInput.style.height = "auto";
    }
    clearPendingImage();
    renderMessages();

    if (imageAction) {
      await handleImageRequest(session, displayPrompt, imageAction, attachedImg);
    } else {
      await streamAiReply(session, displayPrompt, historyPayload, attachedImg);
    }
  }

  async function handleImageRequest(session, promptText, action, attachedImg) {
    setStreamingUI(true);
    abortController = new AbortController();

    const row = document.createElement("div");
    row.className = "msg-row is-ai";
    const statusLabel =
      action === "upscale"
        ? "Memperbesar gambar ke resolusi 4K (3840 px)..."
        : "Membuat gambar dari deskripsimu...";

    row.innerHTML = `
      <div class="ai-avatar">N</div>
      <div class="ai-content">
        <div class="msg-body">
          <span class="loading-status-text">${escapeHtml(statusLabel)}</span>
          <span class="cursor-blink"></span>
        </div>
      </div>
    `;
    chatMessages.appendChild(row);
    scrollToBottom();

    try {
      const payload = {
        prompt: promptText,
        action,
      };
      if (attachedImg) {
        payload.image = {
          mimeType: attachedImg.mimeType,
          data: attachedImg.data,
        };
      }

      const res = await fetch("/api/image", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: abortController.signal,
      });

      const data = await res.json();
      row.remove();

      if (!res.ok || data.error) {
        chatMessages.appendChild(
          createMessageNode({ role: "error", text: data.error || "Gagal memproses gambar." })
        );
      } else {
        session.messages.push({
          role: "model",
          text: data.caption || "Gambar selesai diproses.",
          generatedImageUrl: data.imageUrl,
          imageBadge: data.badge,
        });
        saveSessions();
        renderMessages();
      }
    } catch (err) {
      row.remove();
      if (err.name !== "AbortError") {
        chatMessages.appendChild(
          createMessageNode({ role: "error", text: err.message || "Gagal terhubung ke server gambar." })
        );
      }
    } finally {
      setStreamingUI(false);
      abortController = null;
      scrollToBottom();
      chatInput.focus();
    }
  }

  async function regenerateLastResponse() {
    if (isStreaming) return;
    const session = getActiveSession();
    if (!session || session.messages.length < 2) return;

    if (session.messages[session.messages.length - 1].role === "model") {
      session.messages.pop();
    }
    const lastUserMsg = session.messages[session.messages.length - 1];
    if (!lastUserMsg || lastUserMsg.role !== "user") return;

    const historyPayload = session.messages
      .slice(0, -1)
      .filter((m) => m.role === "user" || m.role === "model")
      .map((m) => ({ role: m.role, text: m.text }));

    saveSessions();
    renderMessages();
    await streamAiReply(session, lastUserMsg.text, historyPayload, null);
  }

  async function streamAiReply(session, messageText, historyPayload, attachedImg) {
    setStreamingUI(true);
    abortController = new AbortController();

    const row = document.createElement("div");
    row.className = "msg-row is-ai";
    row.innerHTML = `
      <div class="ai-avatar">N</div>
      <div class="ai-content">
        <div class="msg-body"><span class="cursor-blink"></span></div>
      </div>
    `;
    chatMessages.appendChild(row);
    const bodyEl = row.querySelector(".msg-body");
    scrollToBottom();

    let accumulatedText = "";

    try {
      const payload = {
        message: messageText,
        mode: currentMode,
        history: historyPayload,
      };
      if (attachedImg) {
        payload.image = {
          mimeType: attachedImg.mimeType,
          data: attachedImg.data,
        };
      }

      const res = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: abortController.signal,
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || `Server error (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed.startsWith("data:")) continue;
          const jsonStr = trimmed.slice(5).trim();
          if (!jsonStr) continue;

          let evt;
          try {
            evt = JSON.parse(jsonStr);
          } catch {
            continue;
          }

          if (evt.error) {
            throw new Error(evt.error);
          }

          if (evt.text) {
            accumulatedText += evt.text;
            bodyEl.innerHTML = renderMarkdown(accumulatedText) + '<span class="cursor-blink"></span>';
            scrollToBottom();
          }
        }
      }

      if (accumulatedText.trim()) {
        session.messages.push({ role: "model", text: accumulatedText.trim() });
        saveSessions();
        renderMessages();
      } else {
        row.remove();
      }
    } catch (err) {
      if (err.name === "AbortError") {
        if (accumulatedText.trim()) {
          session.messages.push({ role: "model", text: accumulatedText.trim() });
          saveSessions();
          renderMessages();
        } else {
          row.remove();
        }
      } else {
        row.remove();
        chatMessages.appendChild(
          createMessageNode({ role: "error", text: err.message || "Gagal terhubung ke server AI." })
        );
      }
    } finally {
      setStreamingUI(false);
      abortController = null;
      scrollToBottom();
      chatInput.focus();
    }
  }

  function stopStreaming() {
    if (abortController) {
      abortController.abort();
    }
  }

  function setStreamingUI(active) {
    isStreaming = active;
    if (active) {
      sendBtn.textContent = "Stop";
      sendBtn.classList.add("is-stop");
    } else {
      sendBtn.textContent = "Kirim";
      sendBtn.classList.remove("is-stop");
    }
  }

  function enhanceCodeBlocks(container) {
    container.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement?.classList.contains("code-block-wrap")) return;

      const codeEl = pre.querySelector("code");
      const langClass = codeEl?.className.match(/language-(\w+)/);
      const lang = langClass ? langClass[1] : "code";

      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";

      const header = document.createElement("div");
      header.className = "code-header";

      const langLabel = document.createElement("span");
      langLabel.textContent = lang;

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "code-copy-btn";
      copyBtn.textContent = "Salin Kode";
      copyBtn.addEventListener("click", () => {
        navigator.clipboard.writeText(codeEl ? codeEl.innerText : pre.innerText);
        copyBtn.textContent = "Tersalin";
        setTimeout(() => (copyBtn.textContent = "Salin Kode"), 1500);
      });

      header.appendChild(langLabel);
      header.appendChild(copyBtn);

      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(header);
      wrap.appendChild(pre);
    });
  }

  function exportActiveSession() {
    const session = getActiveSession();
    if (!session || session.messages.length === 0) return;

    const lines = [`# ${session.title}`, ""];
    session.messages.forEach((m) => {
      lines.push(m.role === "user" ? "## Anda" : "## Nalar");
      lines.push(m.text, "");
    });

    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `nalar-chat-${Date.now()}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function renderMarkdown(text) {
    if (window.marked) {
      marked.setOptions({ breaks: true, gfm: true });
      return marked.parse(text);
    }
    return escapeHtml(text).replace(/\n/g, "<br>");
  }

  function escapeHtml(str) {
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function scrollToBottom() {
    chatScroll.scrollTop = chatScroll.scrollHeight;
  }
})();