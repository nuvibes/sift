import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

const IS_THE_WINDOW: readonly RegExp[] = [
	/^routes\/\+layout\.svelte$/,
	/^lib\/components\/common\/DoorCard\.svelte$/
];

const CEILING = /max-(block-size|inline-size|width|height)\s*:/;
const PINNED = /(min|clamp)\([^;]*\d+(\.\d+)?(px|rem|ch)/;

const WINDOW_FURNITURE = /env\(\s*titlebar-area-/;
const PHONE_STAGE = /--phone-stage-height:\s*calc\(100dvh/;
const BOUNDED = new RegExp(`${CEILING.source}|${PINNED.source}`);

const FIXED_ALLOWED: readonly RegExp[] = [
	/lib\/components\/common\/ContextMenu\.svelte$/,
	/^lib\/components\/AssetModal\.svelte$/,
	/^lib\/components\/player\/MediaStage\.svelte$/,
	/^lib\/components\/common\/Drawer\.svelte$/,
	/^lib\/components\/SettingsModal\.svelte$/,
	/^lib\/components\/common\/DropOffer\.svelte$/,
	/^lib\/components\/shell\/SearchOverlay\.svelte$/,
	/^lib\/components\/common\/Tooltip\.svelte$/,
	/^lib\/components\/common\/TipCard\.svelte$/,
	/^lib\/components\/common\/PageShield\.svelte$/,
	/^lib\/components\/common\/Toaster\.svelte$/,
	/^lib\/components\/player\/MiniPlayer\.svelte$/,
	/^lib\/components\/shell\/WindowBar\.svelte$/,
	/^app\.css$/
];

function sources(): string[] {
	const found: string[] = [];
	const walk = (at: string) => {
		for (const entry of readdirSync(at, { withFileTypes: true })) {
			const path = join(at, entry.name);
			if (entry.isDirectory()) walk(path);
			else if (entry.name.endsWith('.svelte') || entry.name === 'app.css') found.push(path);
		}
	};
	walk(SOURCE);
	return found;
}

interface Offence {
	file: string;
	line: number;
	text: string;
}

function linesOf(body: string): { line: number; text: string }[] {
	const withoutComments = body.replace(/\/\*[\s\S]*?\*\//g, (block) =>
		block.replace(/[^\n]/g, ' ')
	);
	return withoutComments.split('\n').map((text, index) => ({ line: index + 1, text }));
}

function declarations(body: string): { line: number; text: string }[] {
	return linesOf(body).filter((row) => row.text.includes(':'));
}

function allowed(file: string, list: readonly RegExp[]): boolean {
	return list.some((pattern) => pattern.test(file));
}

describe('chrome is measured in pixels, not in screens', () => {
	it('no component sizes or positions itself as a share of the window', () => {
		const offences: Offence[] = [];

		for (const path of sources()) {
			const file = relative(SOURCE, path).replaceAll('\\', '/');
			if (allowed(file, IS_THE_WINDOW)) continue;

			for (const { line, text } of declarations(readFileSync(path, 'utf8'))) {
				if (!/\b\d+(\.\d+)?(vh|vw|dvh|dvw|svh|lvh)\b/.test(text)) continue;
				if (BOUNDED.test(text)) continue;
				if (WINDOW_FURNITURE.test(text)) continue;
				if (file === 'app.css' && PHONE_STAGE.test(text)) continue;

				offences.push({ file, line, text: text.trim() });
			}
		}

		expect(
			offences,
			'A dimension written as a share of the window is a different dimension on every screen.\n' +
				'Use a token, or let it fill what is left as a flex or grid child.\n' +
				offences.map((one) => `  ${one.file}:${one.line}  ${one.text}`).join('\n')
		).toEqual([]);
	});
});

describe('the exemption list is a list of real files', () => {
	it('every exemption names a file that exists', () => {
		const files = sources().map((path) => relative(SOURCE, path).replaceAll('\\', '/'));

		const dead = FIXED_ALLOWED.filter((pattern) => !files.some((file) => pattern.test(file)));

		expect(
			dead.map(String),
			'These exemptions match no file. Delete them, or repoint them at where the file went.'
		).toEqual([]);
	});
});

describe('floating chrome anchors to the app, not to the window', () => {
	it('nothing outside the named list is position: fixed', () => {
		const offences: Offence[] = [];

		for (const path of sources()) {
			const file = relative(SOURCE, path).replaceAll('\\', '/');
			if (allowed(file, FIXED_ALLOWED)) continue;

			for (const { line, text } of declarations(readFileSync(path, 'utf8'))) {
				if (!/position\s*:\s*fixed/.test(text)) continue;
				offences.push({ file, line, text: text.trim() });
			}
		}

		expect(
			offences,
			'`position: fixed` is measured against the WINDOW, and the window is not the app: the\n' +
				'rail takes 208px off the left of it. Use `position: absolute` inside the screen, which\n' +
				'is already a positioned container and follows the rail collapsing on its own.\n' +
				'A modal is the exception, and it is in the list.\n' +
				offences.map((one) => `  ${one.file}:${one.line}  ${one.text}`).join('\n')
		).toEqual([]);
	});

	it('nothing measures a width against the whole window either', () => {
		const offences: Offence[] = [];

		for (const path of sources()) {
			const file = relative(SOURCE, path).replaceAll('\\', '/');
			if (allowed(file, IS_THE_WINDOW) || allowed(file, FIXED_ALLOWED)) continue;

			for (const { line, text } of declarations(readFileSync(path, 'utf8'))) {
				if (!/100vw/.test(text)) continue;
				if (PINNED.test(text)) continue;
				if (WINDOW_FURNITURE.test(text)) continue;
				offences.push({ file, line, text: text.trim() });
			}
		}

		expect(
			offences,
			'A width measured against the window is measured against the rail as well.\n' +
				offences.map((one) => `  ${one.file}:${one.line}  ${one.text}`).join('\n')
		).toEqual([]);
	});
});

describe('a layout is chosen by the room it has', () => {
	const PHONE_LINE = new Set(
		[
			...readFileSync(join(SOURCE, 'lib/components/common/phone-width.svelte.ts'), 'utf8').matchAll(
				/-width: (\d+)px/g
			)
		].map((match) => match[1])
	);

	const ofTheWindow = (body: string) =>
		linesOf(body).filter(
			({ text }) =>
				/@media\b/.test(text) &&
				[...text.matchAll(/width\s*(?::|[<>]=?)\s*(\d+(?:\.\d+)?)/g)].some(
					(match) => !PHONE_LINE.has(match[1])
				)
		);

	it('no @media asks a width but the phone line', () => {
		const offences = sources().flatMap((path) =>
			ofTheWindow(readFileSync(path, 'utf8')).map(({ line, text }) => ({
				file: relative(SOURCE, path).replaceAll('\\', '/'),
				line,
				text: text.trim()
			}))
		);

		expect(
			offences,
			'A width in @media is the width of the window, and the rail may be folded or not in the same\n' +
				'window. Give the box that holds the layout `container-type: inline-size` and ask\n' +
				'`@container (max-width: ...)`.\n' +
				offences.map((one) => `  ${one.file}:${one.line}  ${one.text}`).join('\n')
		).toEqual([]);
	});

	it.each([
		['@media (max-width: 900px) {', 1],
		['@media (width < 640px) {', 1],
		['@media (max-width: 767px), (pointer: coarse) and (max-width: 1023px) {', 0],
		['@media (pointer: coarse) and (max-height: 500px) {', 0],
		['@container (max-width: 800px) {', 0]
	])('%s', (query, found) => {
		expect(ofTheWindow(`\t${query}\n\t\t.a {\n\t\t\tgap: 0;\n\t\t}\n\t}`)).toHaveLength(found);
	});
});

describe('a screen that changes shape names the width once', () => {
	const FLOORS = [
		{ where: 'lib/components/common/phone-width.svelte.ts', name: 'PHONE_WIDTH' },
		{ where: 'lib/components/common/phone-width.svelte.ts', name: 'DESK_WIDTH' },
		{ where: 'routes/downloads/narrow.svelte.ts', name: 'NARROW_DOWNLOADS' },
		{ where: 'routes/downloads/narrow.svelte.ts', name: 'FACTS_UNDER_THE_NAME' }
	];

	const FOLLOWERS = ['routes/downloads/+page.svelte', 'routes/downloads/PasteBox.svelte'];

	it('every floor is declared once, as an absolute length', () => {
		for (const { where, name } of FLOORS) {
			const body = readFileSync(join(SOURCE, where), 'utf8');
			const match = body.match(new RegExp(`${name}\\s*(?::[^=]*)?=\\s*'([^']+)'`));
			expect(match, `${name} is not declared in ${where}`).not.toBeNull();
			expect(
				match![1],
				`${name} is ${match![1]}; a floor written in anything but pixels is a different floor on every screen`
			).toMatch(/^\((max|min)-width: \d+px\)/);
			expect(match![1].match(/(width|height): (?!\d+px\))/g), name).toBeNull();
		}
	});

	it('a screen that follows a floor holds no width of its own', () => {
		const offences: Offence[] = [];
		for (const where of FOLLOWERS) {
			for (const { line, text } of declarations(readFileSync(join(SOURCE, where), 'utf8'))) {
				if (!/@media[^;]*\b(max|min)-width\s*:/.test(text)) continue;
				offences.push({ file: where, line, text: text.trim() });
			}
		}

		expect(
			offences,
			'The downloads screen reshapes at one width, and that width is NARROW_DOWNLOADS in\n' +
				'routes/downloads/narrow.svelte.ts, because the change is to the markup as well as to the\n' +
				'layout. A media query here is a second copy of the number that only CSS can see.\n' +
				offences.map((one) => `  ${one.file}:${one.line}  ${one.text}`).join('\n')
		).toEqual([]);
	});
});

describe('the furniture is the same size on every screen', () => {
	it('every measurement of the frame is an absolute length', () => {
		const css = readFileSync(join(SOURCE, 'app.css'), 'utf8');
		const FURNITURE = [
			'--rail-width',
			'--rail-width-collapsed',
			'--topbar-height',
			'--page-footer-height',
			'--page-measure',
			'--control-height',
			'--control-height-sm',
			'--chip-height',
			'--grid-gutter'
		];

		for (const name of FURNITURE) {
			const match = css.match(new RegExp(`^\\s*${name}:\\s*([^;]+);`, 'm'));
			expect(match, `${name} is not declared in app.css`).not.toBeNull();
			const value = match![1].trim();
			expect(value, `${name} is ${value}; the furniture is the same size on every screen`).toMatch(
				/^\d+(\.\d+)?(px|rem)$/
			);
		}
	});
});
