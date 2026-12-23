// SPDX-License-Identifier: AGPL-3.0-or-later
/* What stops the docs being built: a stray file, and a picture that isn't one of the screens. */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { afterEach, beforeEach, expect, it } from 'vitest';

import { DocRefused } from './read';
import { readSite } from './site';

let site: string;

function write(path: string, text: string): void {
	const file = join(site, path);
	mkdirSync(dirname(file), { recursive: true });
	writeFileSync(file, text);
}

const page = (body: string) => `---\ntitle: Browse\n---\n\n${body}\n`;

beforeEach(() => {
	site = mkdtempSync(join(tmpdir(), 'docs-site-'));
	write('astro.config.mjs', "const DISCORD = 'https://discord.example/invite';");
	write('generated/sidebar.json', JSON.stringify({ library: [], settings: [], routes: {} }));
	write('src/assets/screens/wall.png', 'drawn');
	write('src/assets/other.png', 'drawn');
});

afterEach(() => rmSync(site, { recursive: true, force: true }));

it('refuses a file among the pages that is not one, and names it', () => {
	write('src/content/docs/library/browse.md', page('A wall.'));
	write('src/content/docs/library/notes.txt', 'A note.');
	expect(() => readSite(site)).toThrow(
		new DocRefused(
			`a file the docs pane doesn't read: ${join(site, 'src/content/docs/library/notes.txt')}`
		)
	);
});

it.each([
	['outside the screens', '../../../assets/other.png'],
	['that is not there', '../../../assets/screens/gone.png']
])('refuses a picture %s, and names the page it is on', (_where, src) => {
	write('src/content/docs/library/browse.md', page(`![The wall](${src})`));
	expect(() => readSite(site)).toThrow(
		new DocRefused(`library/browse: a picture that isn't one of the screens: ${src}`)
	);
});
