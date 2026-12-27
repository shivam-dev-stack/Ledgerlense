import { clerkMiddleware } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";
import {
  isExactAuthEntryPath,
  shouldProtectRoute,
} from "@/lib/route-protection";

export default clerkMiddleware(async (auth, request) => {
  const { pathname } = request.nextUrl;

  if (isExactAuthEntryPath(pathname)) {
    const session = await auth();
    if (session.userId) {
      const target =
        process.env.NEXT_PUBLIC_CLERK_AFTER_SIGN_IN_URL || "/dashboard";
      return NextResponse.redirect(new URL(target, request.url));
    }
    return NextResponse.next();
  }

  if (shouldProtectRoute(pathname)) {
    await auth.protect();
  }

  return NextResponse.next();
});

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
