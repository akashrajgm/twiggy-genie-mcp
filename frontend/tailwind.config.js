/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#f0f4f9",
          100: "#dde6f0",
          200: "#bcd0e4",
          300: "#89accf",
          500: "#284d7a",
          600: "#1e3a5f",
          700: "#162d4a",
          900: "#0f1e33",
        },
        gold: {
          400: "#f7be59",
          500: "#f5b041",
          600: "#d9921e",
        },
      },
    },
  },
  plugins: [],
};
