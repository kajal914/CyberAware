(function () {
  const stage = document.getElementById("gameStage");
  if (!stage) return;

  const slug = stage.dataset.slug;
  const debug = stage.dataset.debug === "1";
  const layer = document.getElementById("hotspotLayer");
  const scoreBadge = document.getElementById("gameScoreBadge");
  const hintBtn = document.getElementById("hintBtn");
  const completeCard = document.getElementById("gameCompleteCard");

  const allButtons = Array.from(layer.querySelectorAll(".hotspot"));
  const total = new Set(allButtons.map((b) => b.dataset.id)).size;
  const found = new Set();

  allButtons.forEach((b) => {
    b.style.left = b.dataset.x + "%";
    b.style.top = b.dataset.y + "%";
    b.style.width = b.dataset.w + "%";
    b.style.height = b.dataset.h + "%";
  });

  if (debug) {
    allButtons.forEach((b) => b.classList.add("hotspot-debug"));
  }

  function markFound(id) {
    if (found.has(id)) return;
    found.add(id);

    allButtons
      .filter((b) => b.dataset.id === id)
      .forEach((b) => b.classList.add("hotspot-found"));

    const item = document.getElementById("flag-" + id);
    if (item) {
      item.classList.add("flag-found");
      const status = item.querySelector(".flag-status");
      if (status) status.textContent = "✓";
      const explain = item.querySelector(".flag-explain");
      if (explain) explain.hidden = false;
      item.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    scoreBadge.textContent = found.size + " / " + total + " found";

    if (found.size >= total) {
      onComplete();
    }
  }

  function onComplete() {
    completeCard.hidden = false;
    fetch("/interactive/photo/" + encodeURIComponent(slug) + "/complete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }).catch(() => {});
  }

  layer.addEventListener("click", function (e) {
    const btn = e.target.closest(".hotspot");
    if (!btn) return;
    markFound(btn.dataset.id);
  });

  if (hintBtn) {
    hintBtn.addEventListener("click", function () {
      const remaining = allButtons.filter(
        (b) => !found.has(b.dataset.id)
      );
      if (!remaining.length) return;
      const pick = remaining[Math.floor(Math.random() * remaining.length)];
      pick.classList.add("hotspot-nudge");
      setTimeout(() => pick.classList.remove("hotspot-nudge"), 1600);
      const item = document.getElementById("flag-" + pick.dataset.id);
      if (item) {
        item.classList.add("flag-nudge");
        setTimeout(() => item.classList.remove("flag-nudge"), 1600);
      }
    });
  }
})();
