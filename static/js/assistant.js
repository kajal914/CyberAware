(function () {
  const toggle = document.getElementById("assistantToggle");
  const panel = document.getElementById("assistantPanel");
  const closeBtn = document.getElementById("assistantClose");
  const form = document.getElementById("assistantForm");
  const input = document.getElementById("assistantInput");
  const messages = document.getElementById("assistantMessages");

  if (!toggle || !panel || !form) return;

  function openPanel() {
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    input.focus();
  }

  function closePanel() {
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
  }

  toggle.addEventListener("click", function () {
    if (panel.hidden) {
      openPanel();
    } else {
      closePanel();
    }
  });

  closeBtn.addEventListener("click", closePanel);

  function addMessage(text, who) {
    const el = document.createElement("div");
    el.className = "assistant-msg assistant-msg-" + who;
    el.textContent = text;
    messages.appendChild(el);
    messages.scrollTop = messages.scrollHeight;
    return el;
  }

  function addTyping() {
    const el = document.createElement("div");
    el.className = "assistant-msg assistant-msg-bot assistant-msg-typing";
    el.textContent = "Typing…";
    messages.appendChild(el);
    messages.scrollTop = messages.scrollHeight;
    return el;
  }

  form.addEventListener("submit", async function (e) {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;

    addMessage(text, "user");
    input.value = "";
    input.disabled = true;

    const typingEl = addTyping();

    try {
      const res = await fetch("/api/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });
      const data = await res.json();
      typingEl.remove();

      if (res.ok && data.reply) {
        addMessage(data.reply, "bot");
      } else {
        addMessage(
          data.error || "Something went wrong. Please try again.",
          "bot"
        );
      }
    } catch (err) {
      typingEl.remove();
      addMessage(
        "I couldn't reach the server just now — please try again.",
        "bot"
      );
    } finally {
      input.disabled = false;
      input.focus();
    }
  });
})();