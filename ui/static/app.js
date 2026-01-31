document.addEventListener("DOMContentLoaded", () => {
  const searchInput = document.querySelector("input[name='q']");
  if (searchInput) {
    searchInput.focus();
  }

  const confirmInputs = document.querySelectorAll("input[data-confirm-exact]");
  confirmInputs.forEach((input) => {
    const expected = input.dataset.confirmExact || "";
    const form = input.closest("form");
    if (!form) {
      return;
    }
    const button = form.querySelector("[data-requires-confirm]");
    if (!button) {
      return;
    }
    const updateState = () => {
      const matches = input.value.trim() === expected;
      button.disabled = !matches;
    };
    input.addEventListener("input", updateState);
    updateState();
  });

  const huntModeSelect = document.querySelector("[data-hunt-mode-select]");
  if (huntModeSelect) {
    const updateHuntMode = () => {
      const mode = huntModeSelect.value || "default";
      const sections = document.querySelectorAll("[data-hunt-mode]");
      sections.forEach((section) => {
        if (!section.dataset.huntMode) {
          return;
        }
        if (section.dataset.huntMode === mode) {
          section.classList.remove("hidden");
        } else {
          section.classList.add("hidden");
        }
      });
    };
    huntModeSelect.addEventListener("change", updateHuntMode);
    updateHuntMode();
  }
});

document.addEventListener("click", (event) => {
  const target = event.target;
  if (!target) {
    return;
  }

  const confirmTarget = target.closest && target.closest("[data-confirm]");
  if (confirmTarget) {
    const message = confirmTarget.dataset.confirm || "Are you sure?";
    if (!window.confirm(message)) {
      event.preventDefault();
      return;
    }
  }

  if (target.dataset && target.dataset.copy) {
    const text = target.dataset.copy;
    copyText(text, target);
  }

  if (target.dataset && target.dataset.toggle) {
    const element = document.getElementById(target.dataset.toggle);
    if (element) {
      element.classList.toggle("hidden");
    }
  }
});

function copyText(text, target) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => {
      pulseButton(target);
    });
    return;
  }
  fallbackCopyText(text, target);
}

function fallbackCopyText(text, target) {
  const temp = document.createElement("textarea");
  temp.value = text;
  document.body.appendChild(temp);
  temp.select();
  try {
    document.execCommand("copy");
    pulseButton(target);
  } catch (err) {
    alert("Copy failed. Please copy manually.");
  }
  document.body.removeChild(temp);
}

function pulseButton(target) {
  if (!target) {
    return;
  }
  target.classList.add("copied");
  const original = target.textContent;
  target.textContent = "Copied!";
  setTimeout(() => {
    target.classList.remove("copied");
    target.textContent = original;
  }, 1200);
}
