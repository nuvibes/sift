import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vitest/config';
import type { Plugin, ProxyOptions } from 'vite';
import { fileURLToPath } from 'node:url';

const MOUNTS_ARE_KEPT: Plugin = {
	name: 'mounts-are-kept',
	enforce: 'pre',
	resolveId(source, importer) {
		if (source !== 'svelte' || !/\.test\.ts(\?|$)/.test(importer ?? '')) return null;
		return fileURLToPath(new URL('./src/test-svelte.ts', import.meta.url));
	}
};

export default defineConfig(({ mode }) => ({
	plugins: [
		...(mode === 'test' ? [MOUNTS_ARE_KEPT] : []),
		sveltekit({
			compilerOptions: {
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},

			adapter: adapter({
				pages: '../src/sift/web',
				assets: '../src/sift/web',

				fallback: 'index.html',
				precompress: false,
				strict: false
			}),

			alias: { $lib: 'src/lib' },

			version: { pollInterval: 0 },

			// quirk: A browser enforces a policy in a meta tag and the one in the header together
			csp: {
				mode: 'hash',
				directives: {
					'script-src': ['self']
				}
			}
		})
	],

	server: {
		// quirk: A reset on a socket Vite proxies takes the dev server down unless its error is handled
		proxy: { '/api': devProxy(), '/health': devProxy() }
	},

	// quirk: Svelte resolves to its server build under test, which mounts nothing, unless asked for browser
	resolve: mode === 'test' ? { conditions: ['browser'] } : {},

	test: {
		environment: 'jsdom',
		include: ['src/**/*.test.ts'],
		testTimeout: 20_000,
		hookTimeout: 20_000,
		globalSetup: ['./scripts/unit_on_pinned_node.js'],
		setupFiles: ['./src/test-setup.ts'],

		coverage: {
			provider: 'v8',
			all: true,
			include: ['src/lib/**/*.{ts,svelte}'],
			exclude: ['src/lib/**/*.test.ts', 'src/lib/api/schema.d.ts', 'src/lib/**/*.d.ts'],
			reporter: ['text-summary', 'json-summary'],
			reportsDirectory: './coverage'
		}
	}
}));

function devProxy(): ProxyOptions {
	return {
		target: process.env.SIFT_DEV_API ?? 'http://127.0.0.1:5171',
		ws: true,
		configure: (proxy) => {
			proxy.on('error', (error) => {
				console.warn(`dev proxy: ${error.message}`);
			});
		}
	};
}
