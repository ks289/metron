import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";

export default defineConfig({
	clearScreen: false,
	plugins: [tailwindcss()],
	resolve: { tsconfigPaths: true },
	test: {
		coverage: {
			provider: "v8",
			include: ["src/**/*.{ts,tsx}"],
			exclude: ["src/**/*.test.*"],
			reporter: ["text", "html"],
		},
	},
	server: {
		host: "127.0.0.1",
		port: 5173,
		strictPort: true,
		cors: false,
		proxy: { "/api/": "http://127.0.0.1:8000" },
	},
});
