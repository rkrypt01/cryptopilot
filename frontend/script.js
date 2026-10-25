const walletsInput = document.getElementById("wallets");
const countLabel = document.getElementById("wallet-count");
const analyzeButton = document.getElementById("analyze-btn");
const errorBox = document.getElementById("error");
const progressSection = document.getElementById("progress-section");
const reportSection = document.getElementById("report-section");
const workflowStatus = document.getElementById("workflow-status");
const pdfFrame = document.getElementById("pdf-frame");
const downloadButton = document.getElementById("download-btn");
const expiryNote = document.getElementById("expiry-note");
let currentPdfUrl = null;

function parseWallets() {
  return [...new Set(walletsInput.value.split(/[\n,;]+/).map(x => x.trim()).filter(Boolean))];
}
walletsInput.addEventListener("input", () => {
  countLabel.textContent = `${parseWallets().length} / 5 wallets`;
});

function setAgent(key, status) {
  const item = document.querySelector(`[data-agent="${key}"]`);
  if (!item) return;
  item.classList.remove("active", "done");
  if (status === "active") item.classList.add("active");
  if (status === "done") item.classList.add("done");
  const state = item.querySelector(".step-state");
  state.textContent = status === "active" ? "Running" : status === "done" ? "Completed" : "Waiting";
}

function resetTimeline() {
  ["market", "token", "risk", "advisor", "report"].forEach(key => setAgent(key, "waiting"));
}

function showError(message) {
  errorBox.textContent = message;
}

analyzeButton.addEventListener("click", async () => {
  const wallets = parseWallets();
  showError("");
  reportSection.classList.add("hidden");
  if (!wallets.length) return showError("Enter at least one public wallet address.");
  if (wallets.length > 5) return showError("A maximum of five wallet addresses is supported.");

  resetTimeline();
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

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";
      for (const eventText of events) {
        const line = eventText.split("\n").find(line => line.startsWith("data: "));
        if (!line) continue;
        const event = JSON.parse(line.slice(6));
        if (event.type === "agent_started") {
          setAgent(event.agent, "active");
          workflowStatus.textContent = event.label;
        } else if (event.type === "agent_completed") {
          setAgent(event.agent, "done");
        } else if (event.type === "report_started") {
          setAgent("report", "active");
          workflowStatus.textContent = "Generating PDF";
        } else if (event.type === "completed") {
          setAgent("report", "done");
          workflowStatus.textContent = "Complete";
          if (currentPdfUrl) URL.revokeObjectURL(currentPdfUrl);
          const binary = atob(event.pdf_base64);
          const bytes = new Uint8Array(binary.length);
          for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
          const pdfBlob = new Blob([bytes], { type: "application/pdf" });
          currentPdfUrl = URL.createObjectURL(pdfBlob);
          pdfFrame.src = currentPdfUrl;
          downloadButton.href = currentPdfUrl;
          downloadButton.download = event.filename || "cryptopilot-report.pdf";
          expiryNote.textContent = "The PDF is held temporarily in this browser session only. Download it before closing or refreshing this page.";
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
