import { defineConfig, devices } from '@playwright/test';
import { PRESSED_VIEWPORTS } from './e2e/widths';
import { HOST, mediaOf, portOf } from './e2e/own';
import shards from './e2e/shards.json' with { type: 'json' };

const VISUAL_URL = process.env.VISUAL_URL;

const SHARD = process.env.E2E_SHARD;
const dealt: Record<string, string[]> = shards;
if (SHARD !== undefined && dealt[SHARD] === undefined) {
	throw new Error(
		`E2E_SHARD is ${SHARD}, and e2e/shards.json has ${Object.keys(dealt).join(', ')}`
	);
}
const SPECS = SHARD === undefined ? undefined : dealt[SHARD];

const WORKERS = process.env.E2E_WORKERS ? Number(process.env.E2E_WORKERS) : 4;

export default defineConfig({
	testDir: './e2e',
	fullyParallel: true,
	forbidOnly: !!process.env.CI,
	retries: Number(process.env.E2E_RETRIES ?? 0),
	reporter: process.env.CI
		? [['github'], ['json', { outputFile: 'test-results/report.json' }]]
		: 'list',

	workers: WORKERS,

	expect: { timeout: 10_000 },
	timeout: 60_000,

	use: {
		baseURL: `http://${HOST}:${portOf(0)}`,
		trace: 'on-first-retry',
		screenshot: 'only-on-failure'
	},

	projects: [
		{
			name: 'chromium',
			use: { ...devices['Desktop Chrome'] },
			testIgnore: 'visual.spec.ts',
			...(SPECS ? { testMatch: SPECS.map((file) => `**/${file}`) } : {})
		},
		{
			name: 'visual',
			testMatch: 'visual.spec.ts',
			use: {
				...devices['Desktop Chrome'],
				baseURL: VISUAL_URL,
				viewport: { ...PRESSED_VIEWPORTS[0] },
				deviceScaleFactor: 1,
				contextOptions: { reducedMotion: 'reduce' }
			},
			snapshotPathTemplate: `${process.env.VISUAL_BASELINES ?? '{snapshotDir}'}/{platform}/{arg}{ext}`,
			expect: { toHaveScreenshot: { animations: 'disabled', caret: 'hide', scale: 'css' } }
		}
	],

	webServer: VISUAL_URL
		? undefined
		: Array.from({ length: WORKERS }, (_, slot) => ({
				command:
					slot === 0
						? 'npm run build:ifstale && node e2e/serve.mjs 0'
						: `node e2e/serve.mjs ${slot}`,
				url: `http://${HOST}:${portOf(slot)}/health`,
				env: { E2E_MEDIA: mediaOf(slot) },
				reuseExistingServer: false,
				timeout: 180_000,
				// quirk: Playwright forwards a web server's stderr always but drops its stdout unless it is set to pipe
				stdout: 'pipe' as const
			}))
});
