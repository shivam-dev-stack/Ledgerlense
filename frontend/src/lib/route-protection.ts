const PUBLIC_ROUTE_PREFIXES = ["/sign-in", "/sign-up"] as const;
const BACKEND_PROXY_PREFIX = "/backend";

export function isPublicRoutePath(pathname: string): boolean {
  return PUBLIC_ROUTE_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

export function isExactAuthEntryPath(pathname: string): boolean {
  return PUBLIC_ROUTE_PREFIXES.includes(
    pathname as (typeof PUBLIC_ROUTE_PREFIXES)[number],
  );
}

export function isBackendProxyPath(pathname: string): boolean {
  return (
    pathname === BACKEND_PROXY_PREFIX ||
    pathname.startsWith(`${BACKEND_PROXY_PREFIX}/`)
  );
}

export function shouldProtectRoute(pathname: string): boolean {
  return !isPublicRoutePath(pathname) && !isBackendProxyPath(pathname);
}
