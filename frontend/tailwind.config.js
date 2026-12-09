/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        app: {
          bg: "#07111f",
          panel: "#0b1727",
          elevated: "#102035",
          border: "#1f314a",
          text: "#e8eef8",
          muted: "#95a4bb",
          accent: "#4fd1c5",
          accentStrong: "#2dd4bf",
          user: "#20466b",
          assistant: "#142235",
          danger: "#f87171"
        }
      },
      boxShadow: {
        panel: "0 24px 60px rgba(3, 10, 18, 0.45)",
        glow: "0 0 0 1px rgba(79, 209, 197, 0.14), 0 24px 60px rgba(3, 10, 18, 0.32)"
      },
      borderRadius: {
        "4xl": "2rem"
      },
      fontFamily: {
        sans: ["Space Grotesk", "Manrope", "Segoe UI", "sans-serif"]
      },
      backgroundImage: {
        aurora:
          "radial-gradient(circle at top left, rgba(79, 209, 197, 0.22), transparent 34%), radial-gradient(circle at top right, rgba(96, 165, 250, 0.18), transparent 28%), linear-gradient(160deg, #07111f 0%, #081320 46%, #091827 100%)"
      }
    }
  },
  plugins: []
};
