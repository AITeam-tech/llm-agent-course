import type { NextConfig } from "next";

const apiBaseUrl = process.env.FRONTEND_API_BASE_URL;

if (typeof apiBaseUrl !== "string" || !apiBaseUrl.trim()) {
  throw new Error(
    "FRONTEND_API_BASE_URL must be set before starting or building the frontend.",
  );
}

const backendBaseUrl = apiBaseUrl.replace(/\/$/, "");

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/backend/:path*",
        destination: `${backendBaseUrl}/:path*`,
      },
    ];
  },
};

export default nextConfig;
