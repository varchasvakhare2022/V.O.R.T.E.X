/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        app: {
          bg: "#051214",
          panel: "#071a1c",
          elevated: "#0a2426",
          border: "#1d4a48",
          borderHot: "#4fbfa9",
          text: "#e8fffa",
          muted: "#8ab8b0",
          soft: "#b4d8d1",
          accent: "#78ffe2",
          accentHi: "#a8ffed",
          accentInk: "#032722",
          danger: "#ffb4a8"
        }
      },
      fontFamily: {
        display: ['"Doto"', "ui-monospace", "monospace"],
        mono: ['"Martian Mono"', '"Roamies Arabic"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
        sans: ['"Martian Mono"', '"Roamies Arabic"', "ui-monospace", "Menlo", "monospace"]
      }
    }
  },
  plugins: []
};
