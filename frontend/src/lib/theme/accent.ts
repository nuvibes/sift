// SPDX-License-Identifier: AGPL-3.0-or-later

type Rgb = [number, number, number];

type Lch = [number, number, number];

export interface Ground {
	canvas: string;
	surface3: string;
	surface4: string;
}

export interface AccentFamily {
	accent: string;
	hover: string;
	text: string;
	bg: string;
	ring: string;
}

const TEXT_FLOOR = 4.5;
const ELEMENT_FLOOR = 3;

const TEXT_ON_CARD = 4.7;
const RING_ON_CHIP = 3.05;
const TEXT_ON_CANVAS = 9;

const TEXT_CEILING = 0.78;

const HOVER_STEP = 0.0523;

const TINT_SHARE = 0.22;

const CHROMA_HEADROOM = 0.98;

const LIGHTNESS_STEP = 0.002;

const clamp01 = (n: number): number => Math.min(1, Math.max(0, n));

const toLinear = (c: number): number => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const toGamma = (c: number): number =>
	c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055;

function parseHex(value: string): Rgb {
	const digits = value.trim().replace('#', '');
	const wide =
		digits.length === 3
			? [...digits].map((one) => one + one).join('')
			: digits.length === 8
				? digits.slice(0, 6)
				: digits;
	const at = (index: number) => parseInt(wide.slice(index, index + 2), 16) / 255;
	return [at(0), at(2), at(4)];
}

function toHex(rgb: Rgb): string {
	return (
		'#' +
		rgb
			.map((channel) =>
				Math.round(clamp01(channel) * 255)
					.toString(16)
					.padStart(2, '0')
			)
			.join('')
	);
}

export function isHex(value: string): boolean {
	return /^#[0-9a-fA-F]{6}$/.test(value.trim());
}

function toOklab(rgb: Rgb): [number, number, number] {
	const [r, g, b] = rgb.map(toLinear);
	const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
	const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
	const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
	return [
		0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
		1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
		0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s
	];
}

function fromOklab([lightness, a, b]: [number, number, number]): Rgb {
	const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
	const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
	const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
	return [
		toGamma(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
		toGamma(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
		toGamma(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s)
	];
}

function toLch(rgb: Rgb): Lch {
	const [lightness, a, b] = toOklab(rgb);
	return [lightness, Math.hypot(a, b), (Math.atan2(b, a) * (180 / Math.PI) + 360) % 360];
}

function fromLch([lightness, chroma, hue]: Lch): Rgb {
	const radians = hue * (Math.PI / 180);
	return fromOklab([lightness, chroma * Math.cos(radians), chroma * Math.sin(radians)]);
}

const inGamut = (rgb: Rgb): boolean =>
	rgb.every((channel) => channel >= -0.0005 && channel <= 1.0005);

function chromaCeiling(lightness: number, hue: number): number {
	let low = 0;
	let high = 0.45;
	for (let round = 0; round < 28; round += 1) {
		const middle = (low + high) / 2;
		if (inGamut(fromLch([lightness, middle, hue]))) low = middle;
		else high = middle;
	}
	return low;
}

const snap = (rgb: Rgb): Rgb => parseHex(toHex(rgb));

function at(lightness: number, chroma: number, hue: number): Rgb {
	return snap(
		fromLch([lightness, Math.min(chroma, CHROMA_HEADROOM * chromaCeiling(lightness, hue)), hue])
	);
}

function luminance(rgb: Rgb): number {
	const [r, g, b] = rgb.map(toLinear);
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: Rgb, b: Rgb): number {
	const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
	return (high + 0.05) / (low + 0.05);
}

const WHITE: Rgb = [1, 1, 1];

function fillFor(chosen: Lch, canvas: Rgb): Rgb {
	const [chosenLightness, chroma, hue] = chosen;
	let best: { rgb: Rgb; score: number } | null = null;
	for (let step = 0; step <= 1 / LIGHTNESS_STEP; step += 1) {
		for (const lightness of [
			chosenLightness + step * LIGHTNESS_STEP,
			chosenLightness - step * LIGHTNESS_STEP
		]) {
			if (lightness < 0 || lightness > 1) continue;
			const rgb = at(lightness, chroma, hue);
			const onWhite = contrast(WHITE, rgb) / TEXT_FLOOR;
			const onCanvas = contrast(rgb, canvas) / ELEMENT_FLOOR;
			if (onWhite >= 1 && onCanvas >= 1) return rgb;
			const score = Math.min(onWhite, onCanvas);
			if (best === null || score > best.score) best = { rgb, score };
		}
	}
	return best!.rgb;
}

function textFor(chosen: Lch, fill: Rgb, tint: Rgb, ground: Ground): Rgb {
	const [, chroma, hue] = chosen;
	const canvas = parseHex(ground.canvas);
	const card = parseHex(ground.surface3);
	const chip = parseHex(ground.surface4);
	const from = toLch(fill)[0];

	let legible: Rgb | null = null;
	for (let lightness = from; lightness <= 1; lightness += LIGHTNESS_STEP) {
		const rgb = at(lightness, chroma, hue);
		if (
			contrast(rgb, card) < TEXT_ON_CARD ||
			contrast(rgb, tint) < TEXT_ON_CARD ||
			contrast(rgb, chip) < RING_ON_CHIP
		) {
			continue;
		}
		legible = rgb;
		if (contrast(rgb, canvas) >= TEXT_ON_CANVAS || lightness >= TEXT_CEILING) return rgb;
	}
	return legible ?? WHITE;
}

function tintFor(fill: Rgb, canvas: Rgb): Rgb {
	const front = toOklab(fill);
	const back = toOklab(canvas);
	return snap(
		fromOklab([
			TINT_SHARE * front[0] + (1 - TINT_SHARE) * back[0],
			TINT_SHARE * front[1] + (1 - TINT_SHARE) * back[1],
			TINT_SHARE * front[2] + (1 - TINT_SHARE) * back[2]
		])
	);
}

export function accentFamily(chosen: string, ground: Ground): AccentFamily {
	const canvas = parseHex(ground.canvas);
	const wanted = toLch(parseHex(chosen));
	const [, chroma, hue] = wanted;

	const fill = fillFor(wanted, canvas);
	const tint = tintFor(fill, canvas);
	const text = textFor(wanted, fill, tint, ground);

	const ring = at((toLch(fill)[0] + toLch(text)[0]) / 2, chroma, hue);

	return {
		accent: toHex(fill),
		hover: toHex(at(Math.min(1, toLch(fill)[0] + HOVER_STEP), chroma, hue)),
		text: toHex(text),
		bg: toHex(tint),
		ring: toHex(ring)
	};
}

const SEEN_APART = 0.02;

export function wornDifferently(
	chosen: string,
	worn: string
): 'darker' | 'lighter' | 'softer' | null {
	if (!isHex(chosen) || !isHex(worn)) return null;
	const before = toOklab(parseHex(chosen));
	const after = toOklab(parseHex(worn));
	const apart = Math.hypot(before[0] - after[0], before[1] - after[1], before[2] - after[2]);
	if (apart < SEEN_APART) return null;
	const lighter = after[0] - before[0];
	if (Math.abs(lighter) < SEEN_APART / 2) return 'softer';
	return lighter < 0 ? 'darker' : 'lighter';
}
