const walletsInput   = document.getElementById("wallets");
const countLabel     = document.getElementById("wallet-count");
const analyzeButton  = document.getElementById("analyze-btn");
const errorBox       = document.getElementById("error");
const progressSection = document.getElementById("progress-section");
const reportSection  = document.getElementById("report-section");
const workflowStatus = document.getElementById("workflow-status");
const pdfFrame       = document.getElementById("pdf-frame");
const downloadButton = document.getElementById("download-btn");
const expiryNote     = document.getElementById("expiry-note");
const resetBtn       = document.getElementById("reset-btn");
const progressFill   = document.getElementById("progress-bar-fill");
const progressPct    = document.getElementById("progress-pct");
const activeLabel    = document.getElementById("active-agent-label");
const flowLine       = document.getElementById("agent-flow-line");

let currentPdfUrl  = null;
let completedAgents = [];   // { key, label } in order

// Agent metadata — order matters for the flow line.
const AGENTS = [
  { key: "market",  label: "Market Intelligence" },
  { key: "token",   label: "Token Intelligence" },
  { key: "risk",    label: "Portfolio Risk" },
  { key: "advisor", label: "Portfolio Advisor" },
  { key: "report",  label: "PDF Report" },
];
// Percentage target when each agent *starts* (bar fills as agent begins, hits 100% at end).
const AGENT_START_PCT = { market: 10, token: 25, risk: 55, advisor: 72, report: 88 };
const AGENT_DONE_PCT  = { market: 23, token: 53, risk: 70, advisor: 86, report: 100 };

// ── Progress helpers ────────────────────────────────────────────────────────

function setProgressBar(pct) {
  progressFill.style.width = `${pct}%`;
  progressPct.textContent  = `${Math.round(pct)}%`;
}

function setActiveLabel(html) {
  activeLabel.innerHTML = html;
}

function markAgentRunning(key) {
  const agent = AGENTS.find(a => a.key === key);
  if (!agent) return;
  // Build label: completed agents in green → current blinking → pending muted
  const parts = AGENTS.map(a => {
    if (completedAgents.some(c => c.key === a.key)) {
      return `<span class="agent-done-inline">✓ ${a.label}</span>`;
    }
    if (a.key === key) {
      return `<span class="agent-running">${a.label}</span>`;
    }
    return "";
  }).filter(Boolean);
  setActiveLabel(parts.join(" &nbsp;→&nbsp; "));
}

function markAgentDone(key) {
  const agent = AGENTS.find(a => a.key === key);
  if (agent && !completedAgents.some(c => c.key === key)) {
    completedAgents.push(agent);
  }
  // Rebuild label showing all completed so far in green, next still pending.
  const parts = completedAgents.map(a => `<span class="agent-done-inline">✓ ${a.label}</span>`);
  setActiveLabel(parts.join(" &nbsp;→&nbsp; "));
}

function showFlowLine() {
  flowLine.innerHTML = "";
  AGENTS.forEach((a, i) => {
    const lbl = document.createElement("span");
    lbl.className = "flow-label";
    lbl.textContent = a.label;
    flowLine.appendChild(lbl);
    if (i < AGENTS.length - 1) {
      const arr = document.createElement("span");
      arr.className = "flow-arrow";
      arr.textContent = "→";
      flowLine.appendChild(arr);
    }
  });
  flowLine.classList.remove("hidden");
  setActiveLabel("");  // clear the blinking label; flow line takes over
}

// ── Wallet count ────────────────────────────────────────────────────────────

function parseWallets() {
  return [...new Set(walletsInput.value.split(/[\n,;]+/).map(x => x.trim()).filter(Boolean))];
}
walletsInput.addEventListener("input", () => {
  countLabel.textContent = `${parseWallets().length} / 5 wallets`;
});

// ── Error helper ────────────────────────────────────────────────────────────

function showError(message) {
  errorBox.textContent = message;
}

// ── Reset ────────────────────────────────────────────────────────────────────

function resetUI() {
  reportSection.classList.add("hidden");
  progressSection.classList.add("hidden");
  walletsInput.value = "";
  countLabel.textContent = "0 / 5 wallets";
  showError("");
  completedAgents = [];
  if (currentPdfUrl) { URL.revokeObjectURL(currentPdfUrl); currentPdfUrl = null; }
  workflowStatus.textContent = "Preparing";
  setProgressBar(0);
  setActiveLabel("");
  flowLine.classList.add("hidden");
  flowLine.innerHTML = "";
  walletsInput.focus();
}

resetBtn && resetBtn.addEventListener("click", resetUI);

// ── Analyze ──────────────────────────────────────────────────────────────────

analyzeButton.addEventListener("click", async () => {
  const wallets = parseWallets();
  showError("");
  reportSection.classList.add("hidden");
  if (!wallets.length) return showError("Enter at least one public wallet address.");
  if (wallets.length > 5) return showError("A maximum of five wallet addresses is supported.");

  // Reset progress state
  completedAgents = [];
  flowLine.classList.add("hidden");
  flowLine.innerHTML = "";
  setProgressBar(0);
  setActiveLabel("");
  progressSection.classList.remove("hidden");
  workflowStatus.textContent = "Running";
  analyzeButton.disabled = true;
  analyzeButton.querySelector("span:first-child").textContent = "Analyzing…";

  try {
    const response = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ wallets })
    });
    if (!response.ok || !response.body) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || "Unable to start analysis.");
    }

    const reader  = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";
      for (const eventText of events) {
        const line = eventText.split("\n").find(l => l.startsWith("data: "));
        if (!line) continue;
        const event = JSON.parse(line.slice(6));

        if (event.type === "agent_started") {
          setProgressBar(AGENT_START_PCT[event.agent] || 0);
          markAgentRunning(event.agent);
          workflowStatus.textContent = event.label || event.agent;

        } else if (event.type === "agent_completed") {
          setProgressBar(AGENT_DONE_PCT[event.agent] || 0);
          markAgentDone(event.agent);

        } else if (event.type === "report_started") {
          setProgressBar(AGENT_START_PCT["report"]);
          markAgentRunning("report");
          workflowStatus.textContent = "Generating PDF";

        } else if (event.type === "completed") {
          setProgressBar(100);
          markAgentDone("report");
          workflowStatus.textContent = "Complete";
          showFlowLine();

          if (currentPdfUrl) URL.revokeObjectURL(currentPdfUrl);
          const binary = atob(event.pdf_base64);
          const bytes  = new Uint8Array(binary.length);
          for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
          const pdfBlob   = new Blob([bytes], { type: "application/pdf" });
          currentPdfUrl   = URL.createObjectURL(pdfBlob);
          pdfFrame.src    = currentPdfUrl;
          downloadButton.href     = currentPdfUrl;
          downloadButton.download = event.filename || "cryptopilot-report.pdf";
          expiryNote.textContent  = "The PDF is held temporarily in this browser session only. Download it before closing or refreshing this page.";
          reportSection.classList.remove("hidden");
          reportSection.scrollIntoView({ behavior: "smooth", block: "start" });

        } else if (event.type === "error") {
          throw new Error(event.message);
        }
      }
    }
  } catch (error) {
    workflowStatus.textContent = "Failed";
    showError(error.message || "Analysis failed. Please try again.");
  } finally {
    analyzeButton.disabled = false;
    analyzeButton.querySelector("span:first-child").textContent = "Analyze portfolio";
  }
});
