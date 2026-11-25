import colors from "tailwindcss/colors";
import typography from "@tailwindcss/typography";

/**
 * Visual system (see also src/styles/index.css):
 *  - light theme: page slate-50, white cards, 1px slate-200 borders, subtle shadow, rounded-xl
 *  - text slate-900 / slate-600, 14px base (text-sm)
 *  - ONE accent: indigo-600 (`brand`), only for primary actions, links and the active nav item
 *  - status colours only for status badges (see components/ui.tsx `Badge`)
 *  - spacing on the 4px grid: 1 / 2 / 3 / 4 / 6 / 8  = 4 / 8 / 12 / 16 / 24 / 32 px
 * @type {import('tailwindcss').Config}
 */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: { brand: colors.indigo },
      fontFamily: { sans: ["Inter", "ui-sans-serif", "system-ui", "Segoe UI", "sans-serif"] },
      boxShadow: {
        card: "0 1px 2px 0 rgb(15 23 42 / 0.04), 0 1px 3px 0 rgb(15 23 42 / 0.06)",
        panel: "0 10px 30px -10px rgb(15 23 42 / 0.25)",
      },
      maxWidth: { content: "88rem" },
    },
  },
  plugins: [typography],
};
