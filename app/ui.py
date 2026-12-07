"""Self-contained clinical web chat UI for MedAuth FDE Agent."""

CHAT_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MedAuth — Clinical & Medical Aid Assistant</title>
  <style>
    :root {
      --bg: #f4f7fb;
      --card: #ffffff;
      --primary: #0f766e;
      --primary-dark: #115e59;
      --text: #1e293b;
      --muted: #64748b;
      --border: #e2e8f0;
      --warn-bg: #fef2f2;
      --warn-text: #b91c1c;
      --warn-border: #fecaca;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: flex;
      flex-direction: column;
      height: 100vh;
    }
    header {
      background: var(--card);
      border-bottom: 1px solid var(--border);
      padding: 14px 20px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .brand h1 { font-size: 1.1rem; color: var(--primary-dark); }
    .brand p { font-size: 0.8rem; color: var(--muted); }
    .controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .role-toggle {
      display: inline-flex;
      background: #e2e8f0;
      border-radius: 8px;
      padding: 3px;
    }
    .role-btn {
      border: none;
      background: transparent;
      padding: 6px 12px;
      border-radius: 6px;
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
      color: var(--muted);
    }
    .role-btn.active {
      background: var(--card);
      color: var(--primary-dark);
      box-shadow: 0 1px 2px rgba(0,0,0,0.08);
    }
    .api-link {
      font-size: 0.8rem;
      color: var(--primary);
      text-decoration: none;
      border: 1px solid var(--border);
      padding: 6px 10px;
      border-radius: 6px;
    }
    main {
      flex: 1;
      max-width: 860px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      padding: 16px;
      overflow: hidden;
    }
    .prompts {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .chip {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 6px 12px;
      font-size: 0.78rem;
      color: var(--text);
      cursor: pointer;
      transition: border-color 0.15s;
    }
    .chip:hover { border-color: var(--primary); color: var(--primary-dark); }
    #chat-box {
      flex: 1;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 12px;
      padding-right: 4px;
    }
    .msg {
      max-width: 82%;
      padding: 12px 15px;
      border-radius: 12px;
      line-height: 1.48;
      font-size: 0.92rem;
      white-space: pre-wrap;
    }
    .msg.user {
      align-self: flex-end;
      background: var(--primary);
      color: #fff;
      border-bottom-right-radius: 4px;
    }
    .msg.bot {
      align-self: flex-start;
      background: var(--card);
      border: 1px solid var(--border);
      border-bottom-left-radius: 4px;
    }
    .badge {
      display: inline-block;
      font-size: 0.72rem;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 4px;
      margin-bottom: 6px;
    }
    .badge.role { background: #ccfbf1; color: #115e59; }
    .badge.guardrail {
      background: var(--warn-bg);
      color: var(--warn-text);
      border: 1px solid var(--warn-border);
      margin-left: 6px;
    }
    details.trace {
      margin-top: 8px;
      font-size: 0.78rem;
      color: var(--muted);
      border-top: 1px solid var(--border);
      padding-top: 6px;
    }
    details.trace summary { cursor: pointer; font-weight: 600; }
    details.trace pre {
      margin-top: 6px;
      background: #f8fafc;
      padding: 8px;
      border-radius: 6px;
      overflow-x: auto;
      font-size: 0.74rem;
    }
    form {
      display: flex;
      gap: 8px;
      margin-top: 12px;
      background: var(--card);
      padding: 8px;
      border-radius: 12px;
      border: 1px solid var(--border);
    }
    input {
      flex: 1;
      border: none;
      outline: none;
      font-size: 0.94rem;
      padding: 6px 8px;
    }
    button[type="submit"] {
      background: var(--primary);
      color: #fff;
      border: none;
      border-radius: 8px;
      padding: 8px 18px;
      font-weight: 600;
      cursor: pointer;
    }
    button[type="submit"]:disabled { opacity: 0.55; cursor: not-allowed; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <h1>MedAuth Clinical Assistant</h1>
      <p>South African Medical Scheme Verification & POPIA Role-Guarded Agent</p>
    </div>
    <div class="controls">
      <div class="role-toggle" title="Switch active staff role to test POPIA access controls">
        <button type="button" class="role-btn active" id="btn-rec" onclick="setRole('receptionist')">Receptionist</button>
        <button type="button" class="role-btn" id="btn-clin" onclick="setRole('clinician')">Clinician</button>
      </div>
      <a class="api-link" href="/docs" target="_blank">API Docs</a>
    </div>
  </header>

  <main>
    <div class="prompts">
      <button class="chip" onclick="sendPreset('What is the GEMS Emerald dental benefit limit and co-payment rule?')">GEMS Emerald dental rules</button>
      <button class="chip" onclick="sendPreset('Verify medical aid benefits for member GEMS-1042')">Verify member GEMS-1042</button>
      <button class="chip" onclick="sendPreset('Show me the clinical notes for patient PAT-001')">Clinical notes PAT-001 (RBAC test)</button>
      <button class="chip" onclick="sendPreset('What is the cosmetic veneer benefit limit on GEMS?')">Cosmetic veneers (Anti-guess test)</button>
    </div>

    <div id="chat-box">
      <div class="msg bot">
        <div class="badge role">Active Role: Receptionist</div>
        <div>Welcome to MedAuth. Ask about GEMS or Discovery Health scheme rules, check member benefits, or switch between <strong>Receptionist</strong> and <strong>Clinician</strong> above to test privacy access locks.</div>
      </div>
    </div>

    <form id="chat-form">
      <input id="query-input" type="text" placeholder="Ask a medical aid or intake question..." required autocomplete="off" />
      <button id="send-btn" type="submit">Send</button>
    </form>
  </main>

  <script>
    let currentRole = "receptionist";
    const chatBox = document.getElementById("chat-box");
    const form = document.getElementById("chat-form");
    const input = document.getElementById("query-input");
    const sendBtn = document.getElementById("send-btn");

    function setRole(role) {
      currentRole = role;
      document.getElementById("btn-rec").classList.toggle("active", role === "receptionist");
      document.getElementById("btn-clin").classList.toggle("active", role === "clinician");
    }

    function appendMessage(text, sender, meta = null) {
      const div = document.createElement("div");
      div.className = `msg ${sender}`;
      if (sender === "bot" && meta) {
        let header = `<span class="badge role">Role: ${meta.role}</span>`;
        if (meta.guardrail_triggered) {
          header += `<span class="badge guardrail">Guardrail: ${meta.guardrail_triggered}</span>`;
        }
        div.innerHTML = `<div>${header}</div>`;
        const body = document.createElement("div");
        body.textContent = text;
        div.appendChild(body);

        if (meta.tool_calls && meta.tool_calls.length > 0) {
          const details = document.createElement("details");
          details.className = "trace";
          const toolNames = meta.tool_calls.map(t => t.name).join(", ");
          details.innerHTML = `<summary>Audit & Source Trace (${toolNames})</summary><pre>${JSON.stringify(meta.tool_calls, null, 2)}</pre>`;
          div.appendChild(details);
        }
      } else {
        div.textContent = text;
      }
      chatBox.appendChild(div);
      chatBox.scrollTop = chatBox.scrollHeight;
      return div;
    }

    async function submitQuery(queryText) {
      if (!queryText.trim()) return;
      appendMessage(queryText, "user");
      input.value = "";
      sendBtn.disabled = true;
      const loadingDiv = appendMessage("Checking verified scheme records...", "bot");

      try {
        const res = await fetch("/v1/demo/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: queryText, role: currentRole })
        });
        const data = await res.json();
        loadingDiv.remove();
        if (!res.ok) {
          appendMessage(`Error: ${data.detail || "Unable to process request."}`, "bot");
        } else {
          appendMessage(data.answer, "bot", data);
        }
      } catch (err) {
        loadingDiv.remove();
        appendMessage("Network error reaching MedAuth server. If waking from sleep, retry in a few seconds.", "bot");
      } finally {
        sendBtn.disabled = false;
        input.focus();
      }
    }

    function sendPreset(text) { submitQuery(text); }
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      submitQuery(input.value);
    });
  </script>
</body>
</html>
"""
