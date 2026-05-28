const state = {
  zones: [],
  recognition: null,
  listening: false,
  lastResult: "",
  ai: {
    configured: false,
    model: "",
  },
};

const zoneSelect = document.querySelector("#zoneSelect");
const useAiToggle = document.querySelector("#useAiToggle");
const dictionaryZone = document.querySelector("#dictionaryZone");
const newZone = document.querySelector("#newZone");
const sourceText = document.querySelector("#sourceText");
const translatedOutput = document.querySelector("#translatedOutput");
const translateButton = document.querySelector("#translateButton");
const listenButton = document.querySelector("#listenButton");
const clearButton = document.querySelector("#clearButton");
const copyResultButton = document.querySelector("#copyResultButton");
const detectedZone = document.querySelector("#detectedZone");
const confidenceValue = document.querySelector("#confidenceValue");
const contextMatches = document.querySelector("#contextMatches");
const dictionaryList = document.querySelector("#dictionaryList");
const dictionarySearch = document.querySelector("#dictionarySearch");
const connectionStatus = document.querySelector("#connectionStatus");
const addTermForm = document.querySelector("#addTermForm");
const formMessage = document.querySelector("#formMessage");

document.addEventListener("DOMContentLoaded", init);

async function init() {
  setupSpeechRecognition();
  bindEvents();

  try {
    const health = await apiGet("/api/health");
    state.zones = health.zones || [];
    state.ai = health.ai || state.ai;
    fillZoneSelects();
    configureAiToggle(state.ai);
    updateConnection(true, `${health.terms} jergas${state.ai.configured ? " - IA lista" : ""}`);
    await loadDictionary();
  } catch (error) {
    updateConnection(false, "Sin backend");
    dictionaryList.innerHTML = `<p class="form-message is-error">Inicia el servidor con python backend/app.py.</p>`;
  }
}

function bindEvents() {
  translateButton.addEventListener("click", translateCurrentText);
  clearButton.addEventListener("click", clearTranslator);
  listenButton.addEventListener("click", toggleListening);
  copyResultButton.addEventListener("click", copyTranslation);
  dictionaryZone.addEventListener("change", loadDictionary);
  dictionarySearch.addEventListener("input", debounce(loadDictionary, 180));
  addTermForm.addEventListener("submit", submitNewTerm);
  sourceText.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      translateCurrentText();
    }
  });
}

function fillZoneSelects() {
  for (const zone of state.zones) {
    zoneSelect.appendChild(new Option(zone.name, zone.id));
    dictionaryZone.appendChild(new Option(zone.name, zone.id));
    newZone.appendChild(new Option(zone.name, zone.id));
  }
}

function configureAiToggle(ai) {
  state.ai = ai || state.ai;
  useAiToggle.disabled = !state.ai.configured;
  useAiToggle.checked = Boolean(state.ai.configured);
  useAiToggle.title = state.ai.configured
    ? `Gemini activo (${state.ai.model || "modelo por defecto"})`
    : "Configura GEMINI_API_KEY o GOOGLE_API_KEY en el backend";
}

function setupSpeechRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  if (!SpeechRecognition) {
    listenButton.disabled = true;
    listenButton.textContent = "Audio no disponible";
    return;
  }

  const recognition = new SpeechRecognition();
  recognition.lang = "es-CO";
  recognition.interimResults = true;
  recognition.continuous = false;

  recognition.addEventListener("start", () => {
    state.listening = true;
    listenButton.classList.add("is-listening");
    listenButton.textContent = "Detener dictado";
  });

  recognition.addEventListener("end", () => {
    state.listening = false;
    listenButton.classList.remove("is-listening");
    listenButton.textContent = "Dictar audio";
  });

  recognition.addEventListener("result", (event) => {
    let transcript = "";
    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      transcript += event.results[index][0].transcript;
    }
    sourceText.value = transcript.trim();
  });

  recognition.addEventListener("error", (event) => {
    translatedOutput.textContent = `No se pudo usar el microfono: ${event.error}`;
  });

  state.recognition = recognition;
}

function toggleListening() {
  if (!state.recognition) return;

  if (state.listening) {
    state.recognition.stop();
  } else {
    state.recognition.start();
  }
}

async function translateCurrentText() {
  const text = sourceText.value.trim();
  if (!text) {
    translatedOutput.textContent = "Escribe o dicta una frase para traducir.";
    return;
  }

  setBusy(translateButton, true, "Traduciendo");

  try {
    const result = await apiPost("/api/translate", {
      text,
      zone: zoneSelect.value,
      useAI: useAiToggle.checked && !useAiToggle.disabled,
    });
    state.lastResult = result.translated || "";
    renderTranslation(result);
  } catch (error) {
    translatedOutput.textContent = "No se pudo traducir. Revisa que el backend esté activo.";
  } finally {
    setBusy(translateButton, false, "Traducir");
  }
}

function renderTranslation(result) {
  translatedOutput.textContent = result.translated || "Sin traduccion disponible.";
  detectedZone.textContent = result.detectedZoneName || "Sin detectar";
  confidenceValue.textContent = `${result.confidence || 0}%`;

  const matches = result.matches || [];
  const suggestions = result.suggestedTerms || [];
  const hasAiNote = result.ai?.used || result.ai?.error;

  if (!matches.length && !suggestions.length && !hasAiNote) {
    contextMatches.textContent = result.notes?.[0] || "Sin coincidencias.";
    return;
  }

  contextMatches.innerHTML = "";
  for (const match of matches) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.title = `${match.meaning} (${match.reason})`;
    chip.textContent = `${match.slang} = ${match.standard || "omitir"} · ${match.context}`;
    contextMatches.appendChild(chip);
  }

  for (const term of suggestions) {
    const chip = document.createElement("span");
    chip.className = "chip chip-suggestion";
    chip.title = term.meaning || "Sugerencia de Gemini para revisar antes de guardar.";
    chip.textContent = `Sugerida: ${term.slang} = ${term.standard}`;
    contextMatches.appendChild(chip);
  }

  if (result.ai?.used || result.ai?.error) {
    const chip = document.createElement("span");
    chip.className = result.ai.error ? "chip chip-warning" : "chip chip-ai";
    chip.title = result.ai.error || "Traduccion enriquecida con Gemini desde el backend.";
    chip.textContent = result.ai.error ? "IA no disponible" : `IA: ${result.ai.model}`;
    contextMatches.appendChild(chip);
  }
}

async function loadDictionary() {
  const params = new URLSearchParams({
    zone: dictionaryZone.value || "all",
    q: dictionarySearch.value.trim(),
  });
  const data = await apiGet(`/api/dictionary?${params.toString()}`);
  renderDictionary(data.terms || []);
}

function renderDictionary(terms) {
  dictionaryList.innerHTML = "";

  if (!terms.length) {
    dictionaryList.innerHTML = `<p class="form-message">No hay coincidencias en el diccionario.</p>`;
    return;
  }

  for (const term of terms) {
    const card = document.createElement("article");
    card.className = "term-card";

    const zoneNames = (term.zones || [])
      .map((zoneId) => state.zones.find((zone) => zone.id === zoneId)?.name || zoneId)
      .join(", ");

    card.innerHTML = `
      <header>
        <strong>${escapeHtml(term.slang)}</strong>
        <span class="zone-badge">${escapeHtml(zoneNames)}</span>
      </header>
      <p class="term-standard">${escapeHtml(term.standard || "Se omite en traducción neutra")}</p>
      <p>${escapeHtml(term.meaning || "")}</p>
    `;
    dictionaryList.appendChild(card);
  }
}

async function submitNewTerm(event) {
  event.preventDefault();
  setFormMessage("", "");

  const payload = {
    zone: newZone.value,
    slang: document.querySelector("#newSlang").value.trim(),
    standard: document.querySelector("#newStandard").value.trim(),
    meaning: document.querySelector("#newMeaning").value.trim(),
    keywords: document.querySelector("#newKeywords").value.trim(),
  };

  try {
    const response = await apiPost("/api/terms", payload);
    addTermForm.reset();
    if (state.zones[0]) newZone.value = state.zones[0].id;
    setFormMessage(`Guardado. El diccionario ahora tiene ${response.terms} entradas.`, "success");
    await loadDictionary();
  } catch (error) {
    setFormMessage(error.message || "No se pudo guardar la palabra.", "error");
  }
}

function clearTranslator() {
  sourceText.value = "";
  translatedOutput.textContent = "La traducción aparecerá aquí.";
  detectedZone.textContent = "Sin detectar";
  confidenceValue.textContent = "0%";
  contextMatches.textContent = "Sin coincidencias todavia";
  state.lastResult = "";
}

async function copyTranslation() {
  const value = state.lastResult || translatedOutput.textContent.trim();
  if (!value) return;

  await navigator.clipboard.writeText(value);
  copyResultButton.textContent = "Copiado";
  setTimeout(() => {
    copyResultButton.textContent = "Copiar";
  }, 1200);
}

async function apiGet(path) {
  const response = await fetch(path);
  return parseResponse(response);
}

async function apiPost(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return parseResponse(response);
}

async function parseResponse(response) {
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || "Solicitud no valida.");
  }
  return data;
}

function updateConnection(online, label) {
  connectionStatus.textContent = online ? `Activo · ${label}` : label;
  connectionStatus.classList.toggle("is-online", online);
  connectionStatus.classList.toggle("is-offline", !online);
}

function setBusy(button, busy, label) {
  button.disabled = busy;
  button.textContent = label;
}

function setFormMessage(message, type) {
  formMessage.textContent = message;
  formMessage.classList.toggle("is-error", type === "error");
  formMessage.classList.toggle("is-success", type === "success");
}

function debounce(callback, delay) {
  let timer;
  return (...args) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => callback(...args), delay);
  };
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}
