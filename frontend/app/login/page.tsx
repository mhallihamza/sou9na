"use client";

import { BrandLockup } from "@/components/capmarches-brand";

// Page de connexion — split screen premium. Auth réelle via POST /auth/login.
// Les anciens boutons SSO / lien magique (non câblés) ont été retirés.

import { companyReturnPath } from "@/lib/session-destination";
import { FormEvent, useEffect, useState } from "react";
import { api, getAuth, setAuth } from "../lib";

type Lang = "fr" | "ar";

const T: Record<Lang, Record<string, string>> = {
  fr: {
    heroBadge: "Intelligence marchés publics",
    heroHeading: "Prenez les meilleures décisions avant de répondre.",
    heroSub:
      "Accédez à vos scores de Match personnalisés, à l’analyse des contraintes administratives et à la synthèse quotidienne de vos marchés cibles.",
    feature1: "Filtrage sectoriel de précision",
    feature2: "Synthèse chaque matin",
    feature3: "Explication claire des exigences",
    trustText:
      "« CapMarchés nous fait gagner un temps précieux dans le tri quotidien des avis publics. »",
    trustAuthor: "— Direction générale, PME services — Casablanca",
    secure: "Connexion sécurisée",
    titleSign: "Connexion à votre espace",
    subSign: "Saisissez vos identifiants professionnels pour continuer.",
    emailLabel: "Adresse e-mail professionnelle",
    emailPlaceholder: "nom@entreprise.ma",
    passwordLabel: "Mot de passe",
    showPwd: "Afficher le mot de passe",
    hidePwd: "Masquer le mot de passe",
    forgotPassword: "Mot de passe oublié ?",
    rememberMe: "Rester connecté",
    submitBtn: "Accéder à mon espace",
    verifying: "Vérification en cours...",
    noAccount: "Votre entreprise n’a pas encore de compte ?",
    requestAccess: "Demander un accès",
    footerPrivacy: "Confidentialité",
    footerTerms: "Conditions d’utilisation",
    footerSupport: "Contacter le support",
    loginFailed: "Identifiants invalides. Veuillez réessayer.",
    missingEmail: "Veuillez saisir votre adresse e-mail professionnelle.",
    success: "Authentification réussie. Redirection en cours...",
    supportSubject: "Demande de réinitialisation CapMarchés",
  },
  ar: {
    heroBadge: "استخبارات الصفقات العمومية",
    heroHeading: "اتخذ أفضل القرارات قبل التقديم على الصفقات.",
    heroSub:
      "احصل على درجات توافق مخصصة، وتحليل الشروط الإدارية، والملخص اليومي للصفقات التي تهمك.",
    feature1: "تصفية قطاعية دقيقة",
    feature2: "ملخص يومي صباحي",
    feature3: "شرح واضح للمتطلبات",
    trustText: "« توفر لنا CapMarchés وقتاً ثميناً في فرز الإعلانات العمومية يومياً. »",
    trustAuthor: "— الإدارة العامة، شركة خدمات — الدار البيضاء",
    secure: "اتصال آمن",
    titleSign: "تسجيل الدخول إلى فضائك",
    subSign: "أدخل بيانات الاعتماد المهنية للمتابعة.",
    emailLabel: "البريد الإلكتروني المهني",
    emailPlaceholder: "nom@entreprise.ma",
    passwordLabel: "كلمة المرور",
    showPwd: "إظهار كلمة المرور",
    hidePwd: "إخفاء كلمة المرور",
    forgotPassword: "نسيت كلمة المرور؟",
    rememberMe: "البقاء متصلاً",
    submitBtn: "دخول فضائي",
    verifying: "جارٍ التحقق...",
    noAccount: "ليس لدى شركتك حساب بعد؟",
    requestAccess: "طلب ولوج",
    footerPrivacy: "الخصوصية",
    footerTerms: "شروط الاستخدام",
    footerSupport: "الاتصال بالدعم",
    loginFailed: "بيانات الاعتماد غير صحيحة. يرجى المحاولة مرة أخرى.",
    missingEmail: "يرجى إدخال بريدك الإلكتروني المهني.",
    success: "تم التحقق بنجاح. جاري التوجيه...",
    supportSubject: "طلب إعادة تعيين كلمة المرور - CapMarchés",
  },
};

function destination(role: string) {
  const next = companyReturnPath(window.location.search);
  if (next) return next;
  const query = new URLSearchParams(window.location.search).get("source");
  return query?.startsWith("?") ? "/source" + query : role === "admin" ? "/admin" : "/dashboard";
}

export default function LoginPage() {
  const [lang, setLang] = useState<Lang>("fr");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [remember, setRemember] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState("");
  const [accountUpdated, setAccountUpdated] = useState(false);

  const t = (key: string) => T[lang][key] ?? key;

  useEffect(() => {
    const saved: Lang = window.localStorage.getItem("sou9na-lang") === "ar" ? "ar" : "fr";
    setLang(saved);
    setAccountUpdated(new URLSearchParams(window.location.search).get("account_updated") === "1");
    document.documentElement.lang = saved;
    document.documentElement.dir = saved === "ar" ? "rtl" : "ltr";

    const auth = getAuth();
    if (auth) {
      window.location.replace(destination(auth.role));
    }
  }, []);

  function toggleLang() {
    const next: Lang = lang === "fr" ? "ar" : "fr";
    setLang(next);
    window.localStorage.setItem("sou9na-lang", next);
    document.documentElement.lang = next;
    document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
    setError("");
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");

    if (!email.trim()) {
      setError(t("missingEmail"));
      return;
    }

    setBusy(true);
    try {
      const data = await api<{ token: string; role: "admin" | "entreprise" }>(
        "/auth/login",
        { method: "POST", body: JSON.stringify({ username: email.trim(), password }) },
      );
      setAuth({ token: data.token, role: data.role }, remember);
      setToast(t("success"));
      window.setTimeout(() => {
        window.location.replace(destination(data.role));
      }, 550);
    } catch (exc) {
      setError((exc as Error).message || t("loginFailed"));
      setBusy(false);
    }
  }

  const features = [
    { badge: "98%", tone: "bg-greenbrand/25 text-[#b9dcc9] border-greenbrand/40", label: t("feature1") },
    { badge: "08h", tone: "bg-terra/25 text-[#efc3ae] border-terra/40", label: t("feature2") },
    { badge: "CPS", tone: "bg-amberbrand/25 text-[#f0d59b] border-amberbrand/40", label: t("feature3") },
  ];

  return (
    <div className="premium-app flex min-h-screen flex-col bg-paper text-ink">
      <header className="sticky top-0 z-30 w-full border-b border-line/70 bg-surface/90 px-5 py-3 backdrop-blur-xl sm:px-8">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3">
          <a href="/landing.html" className="flex items-center gap-2.5" aria-label="CapMarchés">
            <BrandLockup/>
            <span className="hidden rounded-full border border-greenbrand/20 bg-greenbg px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-greenbrand sm:inline-block">
              Espace Pro
            </span>
          </a>

          <button
            type="button"
            onClick={toggleLang}
            className="premium-btn premium-btn-secondary !px-3 !py-2 !text-xs"
            aria-label={lang === "fr" ? "Passer en arabe" : "التبديل إلى الفرنسية"}
          >
            <svg className="h-4 w-4 text-muted" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 5h12M9 3v2m1.048 9.5A18.022 18.022 0 016.412 9m6.088 9h7M11 21l5-10 5 10M12.751 5C11.783 10.77 8.07 15.61 3 18.129" />
            </svg>
            <span>{lang === "fr" ? "العربية" : "Français"}</span>
          </button>
        </div>
      </header>

      <main className="flex flex-1 items-center justify-center px-4 py-8 sm:px-8 lg:py-12">
        <div className="premium-fade-in grid w-full max-w-6xl overflow-hidden rounded-[22px] border border-line/80 bg-surface shadow-premium lg:grid-cols-12">
          <section className="relative flex flex-col justify-between overflow-hidden bg-[#173e30] px-8 py-10 text-white lg:col-span-5 lg:px-11 lg:py-12">
            <div className="pointer-events-none absolute inset-0 opacity-[0.13] [background-image:radial-gradient(#8fd3b2_1px,transparent_1px)] [background-size:18px_18px]" />
            <div className="pointer-events-none absolute -bottom-28 -left-24 h-72 w-72 rounded-full bg-greenbrand/25 blur-3xl" />

            <div className="relative z-10">
              <span className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-1 text-[11px] font-bold backdrop-blur-md text-[#b9dcc9]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#7fcaa3]" />
                {t("heroBadge")}
              </span>

              <h2 className="premium-title mt-7 text-3xl font-bold leading-[1.15] lg:text-[2.6rem]">
                {t("heroHeading")}
              </h2>
              <p className="mt-4 max-w-md text-[13px] leading-relaxed text-white/65">{t("heroSub")}</p>

              <div className="mt-8 space-y-3 border-t border-white/10 pt-6">
                {features.map((feature) => (
                  <div key={feature.badge} className="flex items-center gap-3">
                    <span className={`grid h-8 w-8 place-items-center rounded-full border text-[10px] font-bold ${feature.tone}`}>
                      {feature.badge}
                    </span>
                    <span className="text-[13px] text-white/80">{feature.label}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="relative z-10 mt-10 border-t border-white/10 pt-6">
              <p className="text-[12px] leading-relaxed text-white/55">{t("trustText")}</p>
              <p className="mt-2 text-[11px] font-bold text-white/80">{t("trustAuthor")}</p>
            </div>
          </section>

          <section className="flex flex-col justify-between px-6 py-9 sm:px-10 lg:col-span-7 lg:px-12 lg:py-12">
            <div>
              <div className="mb-7">
                <p className="premium-eyebrow">{t("secure")}</p>
                <h1 className="premium-title mt-1.5 text-3xl font-bold text-ink">{t("titleSign")}</h1>
                <p className="mt-2 text-[13px] text-muted">{t("subSign")}</p>
                {accountUpdated && <p className="mt-3 text-sm font-semibold text-greenbrand" role="status">{lang === "ar" ? "تم تحديث الحساب. سجّل الدخول ببياناتك الجديدة." : "Compte mis à jour. Connectez-vous avec vos nouveaux identifiants."}</p>}
              </div>

              {error && (
                <div className="premium-alert mb-5 flex items-start gap-2.5" role="alert">
                  <svg className="mt-0.5 h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z" />
                  </svg>
                  <span>{error}</span>
                </div>
              )}

              <form onSubmit={onSubmit} className="space-y-5">
                <div>
                  <label className="mb-2 block text-xs font-bold text-ink" htmlFor="login-email">
                    {t("emailLabel")}
                  </label>
                  <div className="relative">
                    <svg className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted rtl:left-auto rtl:right-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 8l9 6 9-6M5 6h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z" />
                    </svg>
                    <input
                      id="login-email"
                      type="email"
                      required
                      value={email}
                      onChange={(event) => setEmail(event.target.value)}
                      autoComplete="email"
                      inputMode="email"
                      placeholder={t("emailPlaceholder")}
                      className="premium-input !py-3 !pl-10 !pr-3 rtl:!pl-3 rtl:!pr-10"
                    />
                  </div>
                </div>

                <div>
                  <div className="mb-2 flex items-center justify-between gap-3">
                    <label className="text-xs font-bold text-ink" htmlFor="login-password">{t("passwordLabel")}</label>
                    <a
                      href={`mailto:hamzamhalli95@outlook.com?subject=${encodeURIComponent(t("supportSubject"))}`}
                      className="text-[11px] font-semibold text-greenbrand hover:underline"
                    >
                      {t("forgotPassword")}
                    </a>
                  </div>
                  <div className="relative">
                    <svg className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted rtl:left-auto rtl:right-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z" />
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 11h14a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2Zm2 0V7a5 5 0 0 1 10 0v4" />
                    </svg>
                    <input
                      id="login-password"
                      type={showPwd ? "text" : "password"}
                      required
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      autoComplete="current-password"
                      placeholder="••••••••••••"
                      className="premium-input !py-3 !pl-10 !pr-11 rtl:!pl-11 rtl:!pr-3"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPwd((value) => !value)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted transition hover:text-ink rtl:right-auto rtl:left-3"
                      aria-label={showPwd ? t("hidePwd") : t("showPwd")}
                      aria-pressed={showPwd}
                    >
                      {showPwd ? (
                        <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="m3 3 18 18M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 4.24A9.9 9.9 0 0 1 12 4c5 0 9 4.5 10 8a12.5 12.5 0 0 1-2.2 3.6M6.6 6.6A12.6 12.6 0 0 0 2 12c1 3.5 5 8 10 8a10 10 0 0 0 4.2-.9" />
                        </svg>
                      ) : (
                        <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
                          <circle cx="12" cy="12" r="3" />
                        </svg>
                      )}
                    </button>
                  </div>
                </div>

                <label className="flex cursor-pointer items-center gap-2.5">
                  <input
                    type="checkbox"
                    checked={remember}
                    onChange={(event) => setRemember(event.target.checked)}
                    className="h-4 w-4 rounded border-line accent-greenbrand"
                  />
                  <span className="text-xs text-muted">{t("rememberMe")}</span>
                </label>

                <button type="submit" disabled={busy} className="premium-btn premium-btn-primary w-full !py-3.5 mt-1">
                  {busy ? (
                    <>
                      <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                      {t("verifying")}
                    </>
                  ) : (
                    <>
                      {t("submitBtn")}
                      <svg className="h-4 w-4 rtl:rotate-180" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 12h14m-6-6 6 6-6 6" />
                      </svg>
                    </>
                  )}
                </button>
              </form>
            </div>

            <div className="premium-divider my-8" />

            <p className="text-center text-xs text-muted">
              {t("noAccount")}{" "}
              <a href="/landing.html#acces" className="font-bold text-greenbrand hover:underline">
                {t("requestAccess")}
              </a>
            </p>
          </section>
        </div>
      </main>

      <footer className="w-full border-t border-line/70 bg-surface/70 px-6 py-4">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-2 text-[11px] text-muted sm:flex-row">
          <span>© 2026 CapMarchés — Service d’intelligence marchés publics.</span>
          <div className="flex flex-wrap items-center justify-center gap-4">
            <a href="/landing.html#mentions" className="hover:text-ink">{t("footerPrivacy")}</a>
            <a href="/landing.html#mentions" className="hover:text-ink">{t("footerTerms")}</a>
            <a href={`mailto:hamzamhalli95@outlook.com`} className="hover:text-ink">{t("footerSupport")}</a>
          </div>
        </div>
      </footer>

      {toast && (
        <div className="fixed bottom-5 right-5 z-50 flex max-w-xs items-center gap-2.5 rounded-xl bg-ink px-4 py-3 text-xs text-white shadow-pop rtl:right-auto rtl:left-5" role="status" aria-live="polite">
          <span className="grid h-5 w-5 place-items-center rounded-full bg-greenbrand text-[10px]">✓</span>
          <span>{toast}</span>
        </div>
      )}
    </div>
  );
}
