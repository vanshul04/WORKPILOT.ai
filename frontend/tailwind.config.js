/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#0B0D12",
        surface: {
          DEFAULT: "#121722",
          elevated: "#171D2B",
          hover: "#1C2333"
        },
        border: {
          subtle: "#252C39",
          strong: "#343E50"
        },
        accent: {
          violet: "#7C5CFF",
          indigo: "#6366F1",
          cyan: "#22D3EE"
        }
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          "Segoe UI",
          "sans-serif"
        ],
        mono: [
          "JetBrains Mono",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace"
        ]
      }
    }
  },
  plugins: []
};
