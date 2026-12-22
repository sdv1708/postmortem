import type { Config } from "tailwindcss";
import defaultTheme from "tailwindcss/defaultTheme";

// Direction: a case file on the reviewer's desk. Neutrals are Tailwind `stone`
// (a grey with a faint paper warmth). The one accent is `ink`, a blue-black pen
// color used for the primary selection, links, focus, and evidence citations.
const config: Config = {
  // Resolve from this file, not the working directory, so `npm --prefix frontend run dev`
  // from the repo root still scans the source.
  content: { relative: true, files: ["./src/**/*.{ts,tsx}"] },
  theme: {
    extend: {
      colors: {
        ink: {
          50: "#f1f4fb",
          100: "#e2e8f6",
          200: "#c5d1ee",
          300: "#9db0e0",
          400: "#6f88cc",
          500: "#4a66b8",
          600: "#2f4ea3",
          700: "#263f86",
          800: "#20346c",
          900: "#1b2b57",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", ...defaultTheme.fontFamily.sans],
        mono: ["var(--font-mono)", ...defaultTheme.fontFamily.mono],
        display: ["var(--font-display)", ...defaultTheme.fontFamily.serif],
      },
      transitionTimingFunction: {
        DEFAULT: "cubic-bezier(0.22, 1, 0.36, 1)",
      },
      transitionDuration: {
        DEFAULT: "150ms",
      },
    },
  },
  plugins: [],
};

export default config;
