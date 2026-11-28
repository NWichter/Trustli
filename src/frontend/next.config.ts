import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://backend:8000";

const config: NextConfig = {
  output: "standalone",
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/pitch", destination: "/pitch/index.html" },
      { source: "/pitch/", destination: "/pitch/index.html" },
      { source: "/pitch/video", destination: "/pitch/video.html" },
      { source: "/demo-video", destination: "/demo-video/index.html" },
      { source: "/demo-video/", destination: "/demo-video/index.html" },
    ];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Robots-Tag", value: "noindex, nofollow" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'self' https://trustli.apertool.ch" },
        ],
      },
    ];
  },
};

export default config;
