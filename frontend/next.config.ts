import type { NextConfig } from "next";

const configuredApiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
const apiBaseUrl = configuredApiBaseUrl
  ? configuredApiBaseUrl.replace(/\/+$/, "")
  : null;
const apiV1BaseUrl =
  apiBaseUrl && apiBaseUrl.endsWith("/api/v1")
    ? apiBaseUrl
    : apiBaseUrl
      ? `${apiBaseUrl}/api/v1`
      : null;

const nextConfig: NextConfig = {
  async rewrites() {
    return apiV1BaseUrl
      ? [
          {
            source: "/backend/:path*",
            destination: `${apiV1BaseUrl}/:path*`,
          },
        ]
      : [];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
