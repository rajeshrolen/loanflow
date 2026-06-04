/** Tailwind config for locally-compiled CSS (standalone CLI). */
module.exports = {
  content: ["./app/templates/**/*.html"],
  theme: {
    extend: {
      colors: {
        brand: "rgb(var(--brand-rgb) / <alpha-value>)",
        accent: "rgb(var(--accent-rgb) / <alpha-value>)",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
      },
    },
  },
  // Dynamic class names (built via Jinja, e.g. bg-{{color}}-100) must be safelisted
  // so the JIT compiler keeps them even though they don't appear literally in source.
  safelist: [
    { pattern: /(bg|text|border|from|to)-(slate|gray|emerald|rose|amber|sky|violet|brand|accent)-(50|100|200|300|400|500|600|700)/ },
    "bg-brand", "text-brand", "border-brand", "from-brand", "to-accent",
    "bg-accent", "text-accent", "bg-brand/5", "bg-brand/10", "bg-brand/20",
    "bg-accent/5", "bg-accent/10", "border-brand/20", "ring-brand",
  ],
};
