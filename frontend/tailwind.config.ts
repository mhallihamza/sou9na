import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        ink: "#182a23",
        paper: "#f5f7f4",
        white: "#ffffff",
        greenbrand: "#175a42",
        greenbg: "#e8f3ec",
        amberbrand: "#9a6414",
        amberbg: "#f8eed8",
        redbrand: "#a9362d",
        redbg: "#f7e7e4",
        terra: "#c2603a",
        muted: "#586a62",
        line: "#dce5de",
        surface: "#ffffff",
        "surface-muted": "#f4f7f3",
        "ink-soft": "#3c574a",
        // Alias historiques conservés
        emerald: "#175a42",
        emeraldbg: "#e8f3ec",
        gold: "#9a6414",
        goldbg: "#f8eed8",
        crimson: "#a9362d",
        crimsonbg: "#f7e7e4",
        slate: "#586a62",
        night: "#0a1722",
      },
      fontFamily: {
        display: ["Fraunces", "Georgia", "serif"],
        body: ["Inter", "Arial", "sans-serif"],
        arabic: ["IBM Plex Sans Arabic", "sans-serif"],
      },
      boxShadow: {
        glow: "0 0 40px rgba(31, 107, 82, 0.15)",
        card: "0 8px 30px rgba(15, 30, 46, 0.08)",
        premium: "0 20px 60px rgba(15, 30, 46, 0.12)",
      },
      animation: {
        "fade-up": "fadeUp 0.5s ease-out forwards",
        float: "float 6s ease-in-out infinite",
      },
      keyframes: {
        fadeUp: {
          "0%": { opacity: "0", transform: "translateY(14px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        float: {
          "0%, 100%": { transform: "translateY(0px)" },
          "50%": { transform: "translateY(-10px)" },
        },
      },
    },
  },
  plugins: [],
};
export default config;
