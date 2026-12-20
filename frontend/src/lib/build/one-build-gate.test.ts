/** What the one-build gate refuses, driven with a made-up build.
 *
 * `scripts/check_one_build.js` reads `src/sift/web` after `vite build` and refuses a folder two
 * builds wrote into.
 */

import { describe, expect, it } from 'vitest';

import { oneBuild } from '../../../scripts/lib/one-build.js';

const SHELL = `<link href="/_app/immutable/assets/0.css" rel="stylesheet">
<script>
	__sveltekit_abc = { base: "", version: "7" };
	import("/_app/immutable/entry/start.js").then((kit) => kit.init(__sveltekit_abc));
</script>`;

function build(changes: Record<string, string | null> = {}): Map<string, string> {
	const files: Record<string, string | null> = {
		'index.html': SHELL,
		'_app/version.json': '{"version":"7"}',
		'_app/immutable/assets/0.css': '.a{background:url(./face.jpg)}',
		'_app/immutable/assets/face.jpg': '',
		'_app/immutable/entry/start.js': 'import{x}from"../chunks/a.js";import(`../nodes/0.js`)',
		'_app/immutable/chunks/a.js': 'export const x=1',
		'_app/immutable/nodes/0.js': 'const d=["../chunks/a.js"]',
		'fonts/face.woff2': '',
		...changes
	};
	return new Map(
		Object.entries(files).filter((entry): entry is [string, string] => entry[1] !== null)
	);
}

describe('the one-build gate', () => {
	it('passes one build', () => {
		expect(oneBuild(build())).toEqual([]);
	});

	it('refuses a folder with no page shell', () => {
		expect(oneBuild(build({ 'index.html': null }))).toEqual([expect.stringContaining('no index')]);
	});

	it('refuses a second SvelteKit global', () => {
		const faults = oneBuild(build({ '_app/immutable/chunks/a.js': 'globalThis.__sveltekit_xyz' }));
		expect(faults).toEqual([
			expect.stringContaining('__sveltekit_xyz (_app/immutable/chunks/a.js)')
		]);
	});

	it('refuses a shell whose version is not the recorded one', () => {
		const faults = oneBuild(build({ '_app/version.json': '{"version":"8"}' }));
		expect(faults).toEqual(['index.html is version 7, _app/version.json says 8']);
	});

	it('refuses a version record that does not parse', () => {
		const faults = oneBuild(build({ '_app/version.json': '{' }));
		expect(faults).toEqual([expect.stringContaining('says undefined')]);
	});

	it('refuses a shell with no version', () => {
		const shell = SHELL.replace('version: "7"', '');
		expect(oneBuild(build({ 'index.html': shell }))).toEqual(['index.html names no version']);
	});

	it('refuses a missing file, whoever imports it', () => {
		expect(oneBuild(build({ '_app/immutable/nodes/0.js': null }))).toEqual([
			'_app/immutable/entry/start.js loads _app/immutable/nodes/0.js, which is not there'
		]);
		expect(oneBuild(build({ '_app/immutable/assets/face.jpg': null }))).toEqual([
			expect.stringContaining('0.css loads _app/immutable/assets/face.jpg')
		]);
	});

	it('refuses an immutable file nothing loads, and leaves the rest of the folder alone', () => {
		const faults = oneBuild(build({ '_app/immutable/chunks/old.js': 'export const y=2' }));
		expect(faults).toEqual(['_app/immutable/chunks/old.js is loaded by nothing the page loads']);
	});
});
