(() => {
  if (!document.documentElement.classList.contains("offers-view")) return;

  const translations = {
    fr: {
      title: "Marchés publics ouverts",
      intro: "Recherchez un objet, un acheteur ou une référence, puis consultez l’avis publié.",
      query: "Mot-clé, acheteur ou référence", placeholder: "Ex. maintenance informatique, ONCF, 24/2026",
      type: "Type d’avis", all: "Tous les types",
      appel_offres: "Appel d’offres", consultation: "Consultation", bon_de_commande: "Bon de commande",
      sector: "Secteur", region: "Lieu d’exécution", deadline: "Date limite au plus tard",
      allSectors: "Tous les secteurs", allRegions: "Tous les lieux",
      submit: "Rechercher", previous: "Précédent", next: "Suivant",
      reset: "Réinitialiser", sort: "Trier par", relevance: "Pertinence",
      recent: "Publication récente", soon: "Échéance proche", start: "Chargement des avis ouverts…",
      loading: "Recherche des avis…", empty: "Aucun avis ouvert ne correspond à ces filtres.",
      error: "La recherche est momentanément indisponible. Réessayez.",
      source: "Consulter l’avis ↗", due: "Date limite", page: "Page",
    },
    ar: {
      title: "الصفقات العمومية المفتوحة",
      intro: "ابحث باسم الصفقة أو الجهة المشترية أو المرجع، ثم اطّلع على الإعلان المنشور.",
      query: "كلمة مفتاحية أو جهة مشترية أو مرجع", placeholder: "مثال: صيانة تقنية أو 24/2026",
      type: "نوع الإعلان", all: "جميع الأنواع",
      appel_offres: "طلب عروض", consultation: "استشارة", bon_de_commande: "أمر شراء",
      sector: "القطاع", region: "مكان التنفيذ", deadline: "آخر أجل إلى غاية",
      allSectors: "جميع القطاعات", allRegions: "جميع أماكن التنفيذ",
      submit: "بحث", previous: "السابق", next: "التالي",
      reset: "إعادة الضبط", sort: "الترتيب حسب", relevance: "الصلة بالبحث",
      recent: "آخر المنشورات", soon: "أقرب أجل", start: "جارٍ تحميل الإعلانات المفتوحة…",
      loading: "جارٍ البحث عن الإعلانات…", empty: "لا توجد إعلانات مفتوحة تطابق هذه الفلاتر.",
      error: "البحث غير متاح مؤقتًا. أعد المحاولة.",
      source: "عرض الإعلان ↗", due: "آخر أجل", page: "الصفحة",
    },
  };

  const form = document.getElementById("publicTenderForm");
  const status = document.getElementById("publicTenderStatus");
  const results = document.getElementById("publicTenderResults");
  const pagination = document.getElementById("publicTenderPages");
  const previous = document.getElementById("publicTenderPrevious");
  const next = document.getElementById("publicTenderNext");
  const reset = document.getElementById("publicTenderReset");
  const sort = document.getElementById("publicTenderSort");
  const offerType = document.getElementById("publicTenderType");
  const typeChoices = document.getElementById("publicTenderTypes");
  const limit = 12;
  let offset = 0;
  let filters = new URLSearchParams();
  let controller;
  let page;
  let state = "start";

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = text;
    return node;
  }

  function render() {
    const arabic = document.documentElement.lang === "ar";
    const strings = translations[arabic ? "ar" : "fr"];
    document.querySelectorAll("[data-search-i]").forEach((node) => {
      if (node !== status) node.textContent = strings[node.dataset.searchI];
    });
    document.querySelectorAll("[data-search-placeholder]").forEach((node) => {
      node.placeholder = strings[node.dataset.searchPlaceholder];
    });
    status.textContent = state === "results"
      ? `${strings.page} ${Math.floor(offset / limit) + 1} · ${offset + 1}–${offset + page.items.length}`
      : strings[state];
    results.replaceChildren();
    for (const item of page?.items ?? []) {
      const card = element("article", "", "public-tender-card");
      const label = [strings[item.offer_type], item.reference].filter(Boolean).join(" · ");
      if (label) card.append(element("p", label, "public-tender-label"));
      card.append(element("h3", item.objet ?? item.reference ?? ""));
      const context = [item.organisme, item.region, item.secteur].filter(Boolean).join(" · ");
      if (context) card.append(element("p", context, "muted"));
      if (item.date_remise) {
        const date = new Intl.DateTimeFormat(arabic ? "ar-MA" : "fr-MA", {
          dateStyle: "medium", timeZone: "UTC",
        }).format(new Date(item.date_remise + "T00:00:00Z"));
        card.append(element("p", `${strings.due} · ${date}${item.heure_remise ? " · " + item.heure_remise.slice(0, 5) : ""}`));
      }
      if (item.source_url?.startsWith("https://")) {
        const link = element("a", strings.source, "textbtn");
        link.href = item.source_url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        card.append(link);
      }
      results.append(card);
    }
    pagination.hidden = !page || (!page.has_more && offset === 0);
    previous.disabled = state === "loading" || offset === 0;
    next.disabled = state === "loading" || !page?.has_more;
    results.setAttribute("aria-busy", String(state === "loading"));
  }

  async function loadPage(targetOffset) {
    controller?.abort();
    const request = new AbortController();
    controller = request;
    const params = new URLSearchParams(filters);
    params.set("limit", limit);
    params.set("offset", targetOffset);
    params.set("sort", sort.value);
    state = "loading";
    render();
    const timer = setTimeout(() => request.abort("timeout"), 12000);
    try {
      const response = await fetch(`/api/public/tenders?${params}`, { signal: request.signal });
      if (!response.ok) throw new Error("Search failed");
      const data = await response.json();
      if (controller !== request) return;
      page = data;
      offset = targetOffset;
      state = data.items.length ? "results" : "empty";
    } catch {
      if (controller !== request) return;
      state = "error";
    } finally {
      clearTimeout(timer);
    }
    render();
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    for (const button of typeChoices.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button.dataset.offerType === offerType.value));
    }
    filters = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      if (value.trim()) filters.set(key, value.trim());
    }
    sort.value = filters.has("q") ? "relevance" : "recent";
    page = undefined;
    offset = 0;
    void loadPage(0);
  });
  typeChoices.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-offer-type]");
    if (!button) return;
    offerType.value = button.dataset.offerType;
    form.requestSubmit();
  });
  offerType.closest(".field").hidden = true;
  typeChoices.hidden = false;
  previous.addEventListener("click", () => void loadPage(Math.max(0, offset - limit)));
  next.addEventListener("click", () => void loadPage(offset + limit));
  reset.addEventListener("click", () => {
    form.reset();
    form.requestSubmit();
    form.elements.q.focus();
  });
  sort.addEventListener("change", () => {
    page = undefined;
    offset = 0;
    void loadPage(0);
  });
  new MutationObserver(render).observe(document.documentElement, { attributeFilter: ["lang"] });
  async function loadFilterOptions() {
    const response = await fetch("/api/public/tenders/filters", { signal: AbortSignal.timeout(12000) });
    if (!response.ok) throw new Error("Filter options unavailable");
    const { sectors, regions } = await response.json();
    for (const [select, values] of [[form.elements.sector, sectors], [form.elements.region, regions]]) {
      for (const value of values) select.add(new Option(value, value));
    }
  }
  void loadFilterOptions().catch(() => {
    for (const select of [form.elements.sector, form.elements.region]) select.disabled = true;
  });
  void loadPage(0);
})();
