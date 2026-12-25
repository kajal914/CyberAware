(function () {
  const stage = document.getElementById("videoStage");
  if (!stage) return;

  const slug = stage.dataset.slug;
  const video = document.getElementById("lessonVideo");
  const overlay = document.getElementById("checkpointOverlay");
  const questionEl = document.getElementById("cpQuestion");
  const optionsEl = document.getElementById("cpOptions");
  const explainEl = document.getElementById("cpExplain");
  const continueBtn = document.getElementById("cpContinueBtn");
  const progressBadge = document.getElementById("videoProgressBadge");
  const completeCard = document.getElementById("videoCompleteCard");

  let checkpoints = [];
  try {
    checkpoints = JSON.parse(document.getElementById("checkpointData").textContent);
  } catch (e) {
    checkpoints = [];
  }
  checkpoints.sort((a, b) => a.time - b.time);

  const answered = new Set();
  let activeCp = null;
  let lastTimeSeen = 0;

  function total() {
    return checkpoints.length;
  }

  function updateBadge() {
    progressBadge.textContent = answered.size + " / " + total() + " answered";
  }

  function nextUnanswered(fromTime) {
    return checkpoints.find(
      (cp) => !answered.has(cp.id) && cp.time <= fromTime + 0.05
    );
  }

  function showCheckpoint(cp) {
    activeCp = cp;
    video.pause();
    video.controls = false;
    overlay.hidden = false;
    questionEl.textContent = cp.question;
    explainEl.hidden = true;
    explainEl.textContent = "";
    continueBtn.hidden = true;
    optionsEl.innerHTML = "";

    Object.keys(cp.options).forEach((key) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "cp-option";
      b.textContent = key + ".  " + cp.options[key];
      b.dataset.key = key;
      b.addEventListener("click", () => handleAnswer(cp, key, b));
      optionsEl.appendChild(b);
    });
  }

  function handleAnswer(cp, key, btnEl) {
    if (answered.has(cp.id)) return;
    const correct = key === cp.correct;
    Array.from(optionsEl.children).forEach((b) => {
      b.disabled = true;
      if (b.dataset.key === cp.correct) b.classList.add("cp-option-correct");
    });
    if (!correct) btnEl.classList.add("cp-option-wrong");

    explainEl.hidden = false;
    explainEl.textContent = (correct ? "Correct. " : "Not quite. ") + cp.explanation;
    continueBtn.hidden = false;

    answered.add(cp.id);
    updateBadge();

    if (answered.size >= total()) {
      completeCard.hidden = false;
      fetch("/interactive/video/" + encodeURIComponent(slug) + "/complete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      }).catch(() => {});
    }
  }

  continueBtn.addEventListener("click", function () {
    overlay.hidden = true;
    video.controls = true;
    activeCp = null;
    video.play();
  });

  video.addEventListener("timeupdate", function () {
    if (activeCp) return;
    const t = video.currentTime;
    // catch checkpoints even if timeupdate ticks skip past them
    const due = checkpoints.find(
      (cp) => !answered.has(cp.id) && cp.time <= t && cp.time >= lastTimeSeen - 0.05
    );
    lastTimeSeen = t;
    if (due) showCheckpoint(due);
  });

  video.addEventListener("seeking", function () {
    // don't let people scrub past an unanswered checkpoint
    if (activeCp) return;
    const passed = checkpoints.find(
      (cp) => !answered.has(cp.id) && cp.time < video.currentTime
    );
    if (passed) {
      video.currentTime = passed.time;
    }
  });

  updateBadge();
})();
