import { readFile, writeFile, mkdir, copyFile, readdir, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as fontkit from 'fontkit';
import subsetFont from 'subset-font';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');

const FONT_DIR = join(root, 'static/fonts');
const GENERATED = join(root, 'src/lib/generated');
const ICON_SOURCE = join(root, 'node_modules/material-symbols/material-symbols-rounded.woff2');
const ICON_LIST = join(root, 'src/lib/design/icons.ts');
const ICON_FILE = 'material-symbols-rounded-subset.woff2';

const MAX_ICON_BYTES = 150 * 1024;

const SUBSETS = ['latin', 'latin-ext'];

const TEXT_FACES = [
	{ package: '@fontsource-variable/archivo', prefix: 'archivo', figures: true },
	{ package: '@fontsource-variable/instrument-sans', prefix: 'instrument-sans' },
	{ package: '@fontsource-variable/space-grotesk', prefix: 'space-grotesk', figures: true },
	{ package: '@fontsource-variable/inter', prefix: 'inter' },
	{ package: '@fontsource-variable/geist-mono', prefix: 'geist-mono', figures: true },
	{ package: '@fontsource-variable/geist', prefix: 'geist' },
	{ package: '@fontsource-variable/manrope', prefix: 'manrope', figures: true },
	{ package: '@fontsource-variable/public-sans', prefix: 'public-sans' },
	{ package: '@fontsource-variable/jetbrains-mono', prefix: 'jetbrains-mono', figures: true },
	{ package: '@fontsource-variable/sora', prefix: 'sora' },
	{ package: '@fontsource-variable/dm-sans', prefix: 'dm-sans' }
];

const DIGITS = 'U+30-39';

await rm(FONT_DIR, { recursive: true, force: true });
await mkdir(FONT_DIR, { recursive: true });
await mkdir(GENERATED, { recursive: true });

async function shipLicence(dir, prefix, mustName) {
	let text;
	try {
		text = await readFile(join(dir, 'LICENSE'), 'utf8');
	} catch {
		console.error(`${dir}: no LICENSE file to ship beside the font.`);
		process.exit(1);
	}
	if (!text.includes(mustName)) {
		console.error(`${dir}: its LICENSE does not read as the ${mustName}.`);
		process.exit(1);
	}
	await writeFile(join(FONT_DIR, `${prefix}-LICENSE.txt`), text);
}

async function everyFontHasItsLicence() {
	const names = await readdir(FONT_DIR);
	const licences = new Set(names.filter((name) => name.endsWith('-LICENSE.txt')));
	const orphans = names.filter(
		(name) =>
			name.endsWith('.woff2') &&
			![...licences].some((licence) => name.startsWith(licence.slice(0, -'LICENSE.txt'.length)))
	);
	if (orphans.length > 0) {
		console.error(`fonts shipped with no licence text beside them: ${orphans.join(', ')}`);
		process.exit(1);
	}
	return licences.size;
}

const blocks = [];

for (const face of TEXT_FACES) {
	const dir = join(root, 'node_modules', face.package);
	await shipLicence(dir, face.prefix, 'SIL Open Font License');
	const css = await readFile(join(dir, 'wght.css'), 'utf8');

	for (const block of css.split('@font-face').slice(1)) {
		const file = block.match(/url\(\.\/files\/([^)]+)\)/)?.[1];
		if (!file) continue;

		const subset = file.slice(face.prefix.length + 1, file.indexOf('-wght-'));
		if (!SUBSETS.includes(subset)) continue;

		await copyFile(join(dir, 'files', file), join(FONT_DIR, file));
		const declared = ('@font-face' + block)
			.replace(/url\(\.\/files\/[^)]+\)/, `url(/fonts/${file})`)
			.replace(/font-display:\s*\w+;/, 'font-display: block;')
			.trim();
		blocks.push(declared);

		if (face.figures && subset === 'latin') {
			const family = declared.match(/font-family:\s*'([^']+) Variable';/)?.[1];
			if (!family) {
				console.error(`${face.package}: no variable family name to alias its figures from.`);
				process.exit(1);
			}
			blocks.push(
				declared
					.replace(/font-family:\s*'[^']+';/, `font-family: '${family} Figures';`)
					.replace(/unicode-range:[^;]+;/, `unicode-range: ${DIGITS};`)
			);
		}
	}
}

const declaration = await readFile(ICON_LIST, 'utf8');
const names = [...declaration.matchAll(/^\t'([a-z0-9_]+)',?$/gm)].map((match) => match[1]);

if (names.length === 0) {
	console.error(
		`no icon names found in ${ICON_LIST}.\n` +
			'They are read out of the file by shape, so reformatting the list can hide it from this. ' +
			'Failing here rather than quietly subsetting an empty font.'
	);
	process.exit(1);
}

const source = await readFile(ICON_SOURCE);
const font = fontkit.create(source);

const codepointOfGlyph = new Map();
for (const codepoint of font.characterSet) {
	const glyph = font.glyphForCodePoint(codepoint);
	if (glyph && !codepointOfGlyph.has(glyph.id)) codepointOfGlyph.set(glyph.id, codepoint);
}

const codepoints = {};
const unresolved = [];

for (const name of names) {
	const run = font.layout(name);
	const codepoint = run.glyphs.length === 1 ? codepointOfGlyph.get(run.glyphs[0].id) : undefined;
	if (codepoint === undefined) {
		unresolved.push(name);
		continue;
	}
	codepoints[name] = codepoint.toString(16);
}

if (unresolved.length > 0) {
	console.error(
		`these icon names are not in the font: ${unresolved.join(', ')}.\n` +
			'A name that does not resolve renders as its own letters, which is how a typo ships ' +
			'looking like a design choice. Check the spelling against the icon set.'
	);
	process.exit(1);
}

const AS_A_PICTURE = ['visibility_off'];

for (const name of AS_A_PICTURE) {
	if (codepoints[name] === undefined) {
		console.error(`${name} has to be in the icon list before its outline can be taken.`);
		process.exit(1);
	}
}

const wanted = Object.values(codepoints)
	.map((hex) => String.fromCodePoint(parseInt(hex, 16)))
	.join('');

const subset = await subsetFont(source, wanted, {
	targetFormat: 'woff2',
	noLayoutClosure: true,
	variationAxes: {
		wght: 300,
		GRAD: 0,
		opsz: 20,
		FILL: { min: 0, max: 1, default: 0 }
	}
});

if (subset.length > MAX_ICON_BYTES) {
	console.error(
		`icon subset is ${subset.length} bytes, over the ${MAX_ICON_BYTES} limit.\n` +
			'Either the icon list grew a great deal, or an axis is no longer pinned and the font is ' +
			'carrying variations nothing renders.'
	);
	process.exit(1);
}

await writeFile(join(FONT_DIR, ICON_FILE), subset);
await shipLicence(
	dirname(ICON_SOURCE),
	ICON_FILE.slice(0, ICON_FILE.indexOf('-subset')),
	'Apache License'
);

const outlines = {};
for (const name of AS_A_PICTURE) {
	const codepoint = String.fromCodePoint(parseInt(codepoints[name], 16));
	const baked = fontkit.create(
		await subsetFont(source, codepoint, {
			targetFormat: 'truetype',
			noLayoutClosure: true,
			variationAxes: { wght: 300, GRAD: 0, opsz: 20, FILL: 1 }
		})
	);
	const glyph = baked.glyphForCodePoint(codepoint.codePointAt(0));
	const box = glyph.bbox;
	const SHARE_OF_THE_PICTURE = 0.58;
	const side = Math.max(box.maxX - box.minX, box.maxY - box.minY) / SHARE_OF_THE_PICTURE;
	const middleX = (box.minX + box.maxX) / 2;
	const middleY = (box.minY + box.maxY) / 2;
	outlines[name] = {
		path: glyph.path.toSVG(),
		view: [middleX - side / 2, -middleY - side / 2, side, side].join(' ')
	};
}

blocks.push(
	'@font-face {\n' +
		"  font-family: 'Material Symbols Rounded';\n" +
		'  font-style: normal;\n' +
		'  font-display: block;\n' +
		`  src: url(/fonts/${ICON_FILE}) format('woff2-variations');\n` +
		'}'
);

await writeFile(
	join(GENERATED, 'fonts.css'),
	'/* Generated by scripts/prepare_fonts.js. Do not edit: run `npm run fonts`. */\n\n' +
		blocks.join('\n\n') +
		'\n'
);
await writeFile(
	join(GENERATED, 'icon-codepoints.json'),
	JSON.stringify(codepoints, null, '\t') + '\n'
);
await writeFile(join(GENERATED, 'icon-outlines.json'), JSON.stringify(outlines, null, '\t') + '\n');

const licences = await everyFontHasItsLicence();

console.log(
	`fonts: ${blocks.length} faces staged, ${licences} licence texts beside them; ` +
		`icons ${names.length} glyphs, ${source.length} -> ${subset.length} bytes ` +
		`(${((subset.length / source.length) * 100).toFixed(1)}% of the full font)`
);
