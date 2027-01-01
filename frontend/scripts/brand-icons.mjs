import { chromium } from 'playwright';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');

function sourceMark() {
	const file = readFileSync(join(root, 'src/lib/brand/Mark.svelte'), 'utf8');
	const found = file.match(/<svg[\s\S]*?<\/svg>/);
	if (!found) throw new Error('no <svg> in src/lib/brand/Mark.svelte: did the component change?');
	return found[0].replace(/\sstyle:height="[^"]*"/, '');
}

function swap(text, find, put) {
	if (!text.includes(find)) {
		throw new Error(
			`brand-icons: nothing in the mark matches ${JSON.stringify(find)}. The drawing in ` +
				'src/lib/brand/Mark.svelte has changed shape. Update this script to match it.'
		);
	}
	return text.replace(find, put);
}

const source = sourceMark();

const INK_DARK = '#F1F3F6';
const INK_LIGHT = '#0F1115';
const CHARCOAL = '#0F1115';
const BLUE = '#2563EB';

function mark({ size, ink, grain = BLUE }) {
	let out = swap(source, 'fill="currentColor"', `fill="${ink}"`);
	out = swap(out, '<svg', `<svg height="${size}" style="display:block"`);
	return swap(out, 'fill="var(--sift-accent)"', `fill="${grain}"`);
}

const ICO_SIZES = [16, 24, 32, 48, 64, 128, 256];

const ICO_INSET = 0.62;
const ICO_RADIUS = 0.22;

const ICONS = [
	{ file: 'favicon-32.png', px: 32, inset: 0.78, bg: CHARCOAL, ink: INK_DARK },
	{ file: 'apple-touch-icon.png', px: 180, inset: 0.66, bg: CHARCOAL, ink: INK_DARK },
	{ file: 'icon-192.png', px: 192, inset: 0.7, bg: CHARCOAL, ink: INK_DARK },
	{ file: 'icon-512.png', px: 512, inset: 0.7, bg: CHARCOAL, ink: INK_DARK },
	{ file: 'icon-maskable-512.png', px: 512, inset: 0.52, bg: CHARCOAL, ink: INK_DARK }
];

function faviconSvg() {
	let out = swap(source, 'fill="currentColor"', `fill="${INK_LIGHT}"`);
	out = swap(
		out,
		'>',
		`><style>@media (prefers-color-scheme: dark){ .body { fill: ${INK_DARK} } }</style>`
	);
	out = swap(out, '<path', '<path class="body"');
	return swap(out, 'fill="var(--sift-accent)"', `fill="${BLUE}"`);
}

function lockupSvg(ink) {
	const file = readFileSync(join(root, 'src/lib/brand/Wordmark.svelte'), 'utf8');
	const found = file.match(/<svg[\s\S]*?<\/svg>/);
	if (!found)
		throw new Error('no <svg> in src/lib/brand/Wordmark.svelte: did the component change?');
	const height = found[0].match(/\sstyle:height="[^"]*"/);
	if (!height) throw new Error('the lockup in src/lib/brand/Wordmark.svelte has no style:height');
	let out = found[0].replace(height[0], '');
	out = swap(out, 'fill="currentColor"', `fill="${ink}"`);
	return swap(out, 'fill="var(--sift-accent)"', `fill="${BLUE}"`);
}

for (const [file, ink] of [
	['lockup-dark.svg', INK_DARK],
	['lockup-light.svg', INK_LIGHT]
]) {
	writeFileSync(join(root, 'static/brand', file), `${lockupSvg(ink)}\n`);
	console.log(`wrote static/brand/${file}`);
}
if (process.argv.includes('lockup')) process.exit(0);

const browser = await chromium.launch();
const page = await browser.newPage({ deviceScaleFactor: 1 });

for (const icon of ICONS) {
	const inner = Math.round(icon.px * icon.inset);
	await page.setViewportSize({ width: icon.px, height: icon.px });
	await page.setContent(
		`<body style="margin:0;width:${icon.px}px;height:${icon.px}px;background:${icon.bg};display:flex;align-items:center;justify-content:center">
			${mark({ size: inner, ink: icon.ink })}
		</body>`
	);
	await page.screenshot({ path: join(root, 'static/brand', icon.file) });
	console.log(`wrote static/brand/${icon.file} (${icon.px}px)`);
}

function icoFrom(images) {
	const HEADER = 6;
	const ENTRY = 16;
	const header = Buffer.alloc(HEADER);
	header.writeUInt16LE(0, 0);
	header.writeUInt16LE(1, 2);
	header.writeUInt16LE(images.length, 4);

	const directory = Buffer.alloc(ENTRY * images.length);
	let offset = HEADER + ENTRY * images.length;
	images.forEach(({ size, png }, index) => {
		const at = ENTRY * index;
		directory.writeUInt8(size >= 256 ? 0 : size, at);
		directory.writeUInt8(size >= 256 ? 0 : size, at + 1);
		directory.writeUInt8(0, at + 2);
		directory.writeUInt8(0, at + 3);
		directory.writeUInt16LE(1, at + 4);
		directory.writeUInt16LE(32, at + 6);
		directory.writeUInt32LE(png.length, at + 8);
		directory.writeUInt32LE(offset, at + 12);
		offset += png.length;
	});

	return Buffer.concat([header, directory, ...images.map((one) => one.png)]);
}

const icoImages = [];
for (const size of ICO_SIZES) {
	const inner = Math.round(size * ICO_INSET);
	await page.setViewportSize({ width: size, height: size });
	await page.setContent(
		`<body style="margin:0;width:${size}px;height:${size}px">
			<div style="width:${size}px;height:${size}px;display:flex;align-items:center;justify-content:center;background:${CHARCOAL};border-radius:${Math.round(size * ICO_RADIUS)}px;overflow:hidden">
				${mark({ size: inner, ink: INK_DARK })}
			</div>
		</body>`
	);
	icoImages.push({ size, png: await page.screenshot({ omitBackground: true }) });
	console.log(`rendered ${size}px for the Windows icon`);
}

const icoPath = join(root, '..', 'desktop', 'installer', 'icon.ico');
mkdirSync(dirname(icoPath), { recursive: true });
writeFileSync(icoPath, icoFrom(icoImages));
console.log(`wrote desktop/installer/icon.ico (${ICO_SIZES.join(', ')})`);

await browser.close();

writeFileSync(join(root, 'static/brand/favicon.svg'), `${faviconSvg()}\n`);
console.log('wrote static/brand/favicon.svg');
