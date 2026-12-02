const companyReturnPaths = new Set(["/offres", "/source", "/preparation"]);

export function loginHref(pathname: string, search: string) {
  return companyReturnPaths.has(pathname) ? "/login?" + new URLSearchParams({ next: pathname + search }) : "/login";
}

export function companyReturnPath(search: string) {
  const value = new URLSearchParams(search).get("next");
  if (!value || /[\\\r\n]/.test(value)) return null;
  return companyReturnPaths.has(value.split("?")[0]) ? value : null;
}
