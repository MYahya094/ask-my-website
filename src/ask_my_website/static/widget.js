/*!
 * Ask My Website widget v0.1
 * Vanilla JS, no dependencies. The server injects API_BASE and BUSINESS_NAME.
 * https://github.com/MYahya094/ask-my-website
 */
(function () {
  "use strict";

  var API_BASE = "__API_BASE__";
  var BUSINESS_NAME = "__BUSINESS_NAME__";
  var MAX_TURNS = 6;

  if (window.__askMyWebsiteLoaded) {
    return;
  }
  window.__askMyWebsiteLoaded = true;

  var history = [];
  var isOpen = false;
  var isBusy = false;
  var panel, messagesEl, inputEl, sendBtn, bubbleBtn;

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = text;
    }
    return node;
  }

  function loadStyles() {
    if (document.getElementById("amw-styles")) {
      return;
    }
    var link = document.createElement("link");
    link.id = "amw-styles";
    link.rel = "stylesheet";
    link.href = API_BASE + "/widget.css";
    document.head.appendChild(link);
  }

  function chatIcon() {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "26");
    svg.setAttribute("height", "26");
    svg.setAttribute("aria-hidden", "true");
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("fill", "currentColor");
    path.setAttribute(
      "d",
      "M12 3C6.5 3 2 6.9 2 11.7c0 2.4 1.1 4.6 3 6.2L4 21l4.1-1.6c1.2.4 2.5.6 3.9.6 5.5 0 10-3.9 10-8.7S17.5 3 12 3z"
    );
    svg.appendChild(path);
    return svg;
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function addMessage(role, text) {
    var row = el("div", "amw-msg amw-msg-" + role);
    var bubble = el("div", "amw-bubble", text);
    row.appendChild(bubble);
    messagesEl.appendChild(row);
    scrollToBottom();
    return row;
  }

  function addTyping() {
    var row = el("div", "amw-msg amw-msg-assistant amw-typing-row");
    var bubble = el("div", "amw-bubble amw-typing");
    bubble.setAttribute("aria-label", "Typing");
    for (var i = 0; i < 3; i++) {
      bubble.appendChild(el("span", "amw-dot"));
    }
    row.appendChild(bubble);
    messagesEl.appendChild(row);
    scrollToBottom();
    return row;
  }

  function renderSources(row, sources) {
    if (!sources || !sources.length) {
      return;
    }
    var wrap = el("div", "amw-sources");
    wrap.appendChild(el("div", "amw-sources-title", "Sources"));
    var list = el("ul", "amw-sources-list");
    sources.forEach(function (source) {
      var item = el("li");
      var link = el("a", "amw-source-link", source.title || source.url);
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.appendChild(link);
      list.appendChild(item);
    });
    wrap.appendChild(list);
    row.appendChild(wrap);
  }

  function renderHandoff(row, data) {
    var line = el("div", "amw-handoff");
    var email = data.handoff_email;
    var phone = data.handoff_phone;
    if (!email && !phone) {
      line.textContent = "Please contact us directly and we will help.";
    } else {
      line.appendChild(document.createTextNode("Prefer to talk to a person? "));
      if (email) {
        line.appendChild(document.createTextNode("Email "));
        var mail = el("a", null, email);
        mail.href = "mailto:" + email;
        line.appendChild(mail);
      }
      if (email && phone) {
        line.appendChild(document.createTextNode(" or "));
      }
      if (phone) {
        line.appendChild(document.createTextNode(email ? "call " : "Call "));
        var tel = el("a", null, phone);
        tel.href = "tel:" + phone.replace(/[^+\d]/g, "");
        line.appendChild(tel);
      }
      line.appendChild(document.createTextNode("."));
    }
    row.appendChild(line);
  }

  function remember(role, content) {
    history.push({ role: role, content: content });
    if (history.length > MAX_TURNS) {
      history = history.slice(history.length - MAX_TURNS);
    }
  }

  function setBusy(value) {
    isBusy = value;
    inputEl.disabled = value;
    sendBtn.disabled = value;
  }

  function send(question) {
    if (isBusy) {
      return;
    }
    question = (question || "").trim();
    if (!question) {
      return;
    }
    addMessage("user", question);
    var priorHistory = history.slice();
    remember("user", question);
    inputEl.value = "";
    setBusy(true);
    var typingRow = addTyping();

    var controller = typeof AbortController === "function" ? new AbortController() : null;
    var timer = controller ? setTimeout(function () { controller.abort(); }, 45000) : null;

    fetch(API_BASE + "/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: question, history: priorHistory }),
      signal: controller ? controller.signal : undefined
    })
      .then(function (response) {
        return response.json().then(function (data) {
          return { ok: response.ok, status: response.status, data: data };
        });
      })
      .then(function (result) {
        messagesEl.removeChild(typingRow);
        if (!result.ok) {
          var detail = (result.data && result.data.detail) || "Something went wrong.";
          if (result.status === 429) {
            detail = "You are sending questions too quickly. Please wait a minute.";
          }
          addMessage("assistant", typeof detail === "string" ? detail : "Something went wrong.");
          return;
        }
        var data = result.data;
        var row = addMessage("assistant", data.answer || "");
        renderSources(row, data.sources);
        if (data.handoff) {
          renderHandoff(row, data);
        }
        remember("assistant", data.answer || "");
        scrollToBottom();
      })
      .catch(function () {
        if (typingRow.parentNode) {
          messagesEl.removeChild(typingRow);
        }
        addMessage("assistant", "Sorry, I could not reach the server. Please try again.");
      })
      .then(function () {
        if (timer) {
          clearTimeout(timer);
        }
        setBusy(false);
        inputEl.focus();
      });
  }

  function openPanel() {
    isOpen = true;
    panel.classList.add("amw-open");
    panel.setAttribute("aria-hidden", "false");
    bubbleBtn.setAttribute("aria-expanded", "true");
    bubbleBtn.setAttribute("aria-label", "Close chat");
    if (!messagesEl.childNodes.length) {
      addMessage("assistant", "Hi! Ask me anything about " + BUSINESS_NAME + ".");
    }
    setTimeout(function () { inputEl.focus(); }, 50);
  }

  function closePanel() {
    isOpen = false;
    panel.classList.remove("amw-open");
    panel.setAttribute("aria-hidden", "true");
    bubbleBtn.setAttribute("aria-expanded", "false");
    bubbleBtn.setAttribute("aria-label", "Open chat");
    bubbleBtn.focus();
  }

  function togglePanel() {
    if (isOpen) {
      closePanel();
    } else {
      openPanel();
    }
  }

  function build() {
    loadStyles();

    var root = el("div", "amw-root");
    root.setAttribute("data-ask-my-website", "0.1");

    bubbleBtn = el("button", "amw-launcher");
    bubbleBtn.type = "button";
    bubbleBtn.setAttribute("aria-label", "Open chat");
    bubbleBtn.setAttribute("aria-expanded", "false");
    bubbleBtn.setAttribute("aria-controls", "amw-panel");
    bubbleBtn.appendChild(chatIcon());
    bubbleBtn.addEventListener("click", togglePanel);

    panel = el("section", "amw-panel");
    panel.id = "amw-panel";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Chat with " + BUSINESS_NAME);
    panel.setAttribute("aria-hidden", "true");

    var header = el("header", "amw-header");
    var title = el("div", "amw-title", BUSINESS_NAME);
    var closeBtn = el("button", "amw-close", "×");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "Close chat");
    closeBtn.addEventListener("click", closePanel);
    header.appendChild(title);
    header.appendChild(closeBtn);

    messagesEl = el("div", "amw-messages");
    messagesEl.setAttribute("aria-live", "polite");

    var form = el("form", "amw-form");
    inputEl = el("input", "amw-input");
    inputEl.type = "text";
    inputEl.name = "question";
    inputEl.placeholder = "Ask a question...";
    inputEl.maxLength = 500;
    inputEl.autocomplete = "off";
    inputEl.setAttribute("aria-label", "Your question");
    sendBtn = el("button", "amw-send", "Send");
    sendBtn.type = "submit";
    form.appendChild(inputEl);
    form.appendChild(sendBtn);
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      send(inputEl.value);
    });

    var footer = el("div", "amw-footer", "Answers come only from this website.");

    panel.appendChild(header);
    panel.appendChild(messagesEl);
    panel.appendChild(form);
    panel.appendChild(footer);

    root.appendChild(panel);
    root.appendChild(bubbleBtn);
    document.body.appendChild(root);

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && isOpen) {
        closePanel();
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", build);
  } else {
    build();
  }
})();
