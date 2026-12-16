/*
 * A QR code, made in the page so what it carries never leaves it: byte mode, error correction
 * level M, the smallest version that holds the text. The layout follows ISO/IEC 18004.
 */

/** Light modules around the code, as the standard asks, so a camera finds its edge. */
export const QUIET_ZONE = 4;

/* Level M, by version (index 0 unused). */
const ECC_PER_BLOCK = [
	-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28,
	28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28
];
const BLOCKS = [
	-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25,
	26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49
];

/* The two bits level M is written as in the format information. */
const LEVEL_M = 0b00;

/** Rows of modules, top first; true is dark. */
type QrMatrix = boolean[][];

/** The text as a matrix, or an error when it is too long for any version. */
export function qrMatrix(text: string): QrMatrix {
	const bytes = new TextEncoder().encode(text);
	const version = versionFor(bytes.length);
	const code = new Grid(version);
	code.drawFunctionPatterns();
	code.drawCodewords(withEcc(dataCodewords(bytes, version), version));
	code.chooseMask();
	return code.modules;
}

/** One SVG path for the dark modules, offset by the quiet zone. */
export function qrPath(matrix: QrMatrix): string {
	const parts: string[] = [];
	matrix.forEach((row, y) => {
		let x = 0;
		while (x < row.length) {
			if (!row[x]) {
				x += 1;
				continue;
			}
			let run = 1;
			while (row[x + run]) run += 1;
			parts.push(`M${x + QUIET_ZONE} ${y + QUIET_ZONE}h${run}v1h-${run}z`);
			x += run;
		}
	});
	return parts.join('');
}

/** The side of the drawn square, quiet zone included. */
export function qrSide(matrix: QrMatrix): number {
	return matrix.length + QUIET_ZONE * 2;
}

/**
 * The code as an SVG picture's address, for an `<img>`: black on white in every theme, since a
 * camera reads it that way round.
 */
export function qrPicture(text: string): string {
	const matrix = qrMatrix(text);
	const side = qrSide(matrix);
	const svg =
		`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${side} ${side}" shape-rendering="crispEdges">` +
		`<rect width="${side}" height="${side}" fill="white"/>` +
		`<path d="${qrPath(matrix)}" fill="black"/></svg>`;
	return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function rawDataModules(version: number): number {
	let result = (16 * version + 128) * version + 64;
	if (version >= 2) {
		const aligns = Math.floor(version / 7) + 2;
		result -= (25 * aligns - 10) * aligns - 55;
		if (version >= 7) result -= 36;
	}
	return result;
}

function dataCapacity(version: number): number {
	return Math.floor(rawDataModules(version) / 8) - ECC_PER_BLOCK[version] * BLOCKS[version];
}

function countBits(version: number): number {
	return version <= 9 ? 8 : 16;
}

function versionFor(length: number): number {
	for (let version = 1; version <= 40; version += 1) {
		if (4 + countBits(version) + length * 8 <= dataCapacity(version) * 8) return version;
	}
	throw new RangeError('Too long for a QR code.');
}

function dataCodewords(bytes: Uint8Array, version: number): number[] {
	const bits: number[] = [];
	const put = (value: number, length: number) => {
		for (let i = length - 1; i >= 0; i -= 1) bits.push((value >>> i) & 1);
	};
	put(0b0100, 4);
	put(bytes.length, countBits(version));
	for (const byte of bytes) put(byte, 8);
	const capacity = dataCapacity(version) * 8;
	put(0, Math.min(4, capacity - bits.length));
	put(0, (8 - (bits.length % 8)) % 8);
	for (let pad = 0xec; bits.length < capacity; pad ^= 0xec ^ 0x11) put(pad, 8);
	const words: number[] = [];
	for (let i = 0; i < bits.length; i += 8) {
		words.push(bits.slice(i, i + 8).reduce((word, bit) => (word << 1) | bit, 0));
	}
	return words;
}

/** Split into blocks, each given its error correction, then interleaved. */
function withEcc(data: number[], version: number): number[] {
	const blocks = BLOCKS[version];
	const eccLength = ECC_PER_BLOCK[version];
	const raw = Math.floor(rawDataModules(version) / 8);
	const shortBlocks = blocks - (raw % blocks);
	const shortLength = Math.floor(raw / blocks);
	const divisor = rsDivisor(eccLength);
	const made: number[][] = [];
	let at = 0;
	for (let i = 0; i < blocks; i += 1) {
		const take = shortLength - eccLength + (i < shortBlocks ? 0 : 1);
		const block = data.slice(at, at + take);
		at += take;
		const ecc = rsRemainder(block, divisor);
		if (i < shortBlocks) block.push(0);
		made.push([...block, ...ecc]);
	}
	const result: number[] = [];
	for (let i = 0; i < made[0].length; i += 1) {
		made.forEach((block, j) => {
			if (i !== shortLength - eccLength || j >= shortBlocks) result.push(block[i]);
		});
	}
	return result;
}

/** Multiplication in GF(2^8) over the polynomial 0x11D. */
export function gfMultiply(x: number, y: number): number {
	let z = 0;
	for (let i = 7; i >= 0; i -= 1) {
		z = (z << 1) ^ ((z >>> 7) * 0x11d);
		z ^= ((y >>> i) & 1) * x;
	}
	return z & 0xff;
}

function rsDivisor(degree: number): number[] {
	const result = new Array<number>(degree).fill(0);
	result[degree - 1] = 1;
	let root = 1;
	for (let i = 0; i < degree; i += 1) {
		for (let j = 0; j < degree; j += 1) {
			result[j] = gfMultiply(result[j], root);
			if (j + 1 < degree) result[j] ^= result[j + 1];
		}
		root = gfMultiply(root, 0x02);
	}
	return result;
}

/** The error correction codewords for one block. */
export function rsEcc(data: number[], degree: number): number[] {
	return rsRemainder(data, rsDivisor(degree));
}

function rsRemainder(data: number[], divisor: number[]): number[] {
	const result = new Array<number>(divisor.length).fill(0);
	for (const byte of data) {
		const factor = byte ^ (result.shift() as number);
		result.push(0);
		divisor.forEach((coefficient, i) => (result[i] ^= gfMultiply(coefficient, factor)));
	}
	return result;
}

/** The 15 format bits for level M and a mask, as the code carries them. */
export function formatBits(mask: number): number {
	const data = (LEVEL_M << 3) | mask;
	let rem = data;
	for (let i = 0; i < 10; i += 1) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
	return ((data << 10) | rem) ^ 0x5412;
}

function versionBits(version: number): number {
	let rem = version;
	for (let i = 0; i < 12; i += 1) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
	return (version << 12) | rem;
}

function alignmentPositions(version: number): number[] {
	if (version === 1) return [];
	const count = Math.floor(version / 7) + 2;
	const step = version === 32 ? 26 : Math.ceil((version * 4 + 4) / (count * 2 - 2)) * 2;
	const result = [6];
	for (let at = version * 4 + 10; result.length < count; at -= step) result.splice(1, 0, at);
	return result;
}

function masked(mask: number, x: number, y: number): boolean {
	switch (mask) {
		case 0:
			return (x + y) % 2 === 0;
		case 1:
			return y % 2 === 0;
		case 2:
			return x % 3 === 0;
		case 3:
			return (x + y) % 3 === 0;
		case 4:
			return (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0;
		case 5:
			return ((x * y) % 2) + ((x * y) % 3) === 0;
		case 6:
			return (((x * y) % 2) + ((x * y) % 3)) % 2 === 0;
		default:
			return (((x + y) % 2) + ((x * y) % 3)) % 2 === 0;
	}
}

class Grid {
	readonly version: number;
	readonly size: number;
	readonly modules: QrMatrix;
	readonly reserved: boolean[][];

	constructor(version: number) {
		this.version = version;
		this.size = version * 4 + 17;
		this.modules = Array.from({ length: this.size }, () =>
			new Array<boolean>(this.size).fill(false)
		);
		this.reserved = Array.from({ length: this.size }, () =>
			new Array<boolean>(this.size).fill(false)
		);
	}

	#set(x: number, y: number, dark: boolean): void {
		this.modules[y][x] = dark;
		this.reserved[y][x] = true;
	}

	drawFunctionPatterns(): void {
		const size = this.size;
		for (let i = 0; i < size; i += 1) {
			this.#set(6, i, i % 2 === 0);
			this.#set(i, 6, i % 2 === 0);
		}
		this.#finder(3, 3);
		this.#finder(size - 4, 3);
		this.#finder(3, size - 4);
		const aligns = alignmentPositions(this.version);
		const last = aligns.length - 1;
		aligns.forEach((ax, i) =>
			aligns.forEach((ay, j) => {
				const onFinder = (i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0);
				if (!onFinder) this.#alignment(ax, ay);
			})
		);
		this.#format(0);
		this.#version();
	}

	#finder(cx: number, cy: number): void {
		for (let dy = -4; dy <= 4; dy += 1) {
			for (let dx = -4; dx <= 4; dx += 1) {
				const x = cx + dx;
				const y = cy + dy;
				if (x < 0 || y < 0 || x >= this.size || y >= this.size) continue;
				const ring = Math.max(Math.abs(dx), Math.abs(dy));
				this.#set(x, y, ring !== 2 && ring !== 4);
			}
		}
	}

	#alignment(cx: number, cy: number): void {
		for (let dy = -2; dy <= 2; dy += 1) {
			for (let dx = -2; dx <= 2; dx += 1) {
				this.#set(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
			}
		}
	}

	#format(mask: number): void {
		const bits = formatBits(mask);
		const bit = (i: number) => ((bits >>> i) & 1) === 1;
		const size = this.size;
		for (let i = 0; i <= 5; i += 1) this.#set(8, i, bit(i));
		this.#set(8, 7, bit(6));
		this.#set(8, 8, bit(7));
		this.#set(7, 8, bit(8));
		for (let i = 9; i < 15; i += 1) this.#set(14 - i, 8, bit(i));
		for (let i = 0; i < 8; i += 1) this.#set(size - 1 - i, 8, bit(i));
		for (let i = 8; i < 15; i += 1) this.#set(8, size - 15 + i, bit(i));
		this.#set(8, size - 8, true);
	}

	#version(): void {
		if (this.version < 7) return;
		const bits = versionBits(this.version);
		for (let i = 0; i < 18; i += 1) {
			const dark = ((bits >>> i) & 1) === 1;
			const a = this.size - 11 + (i % 3);
			const b = Math.floor(i / 3);
			this.#set(a, b, dark);
			this.#set(b, a, dark);
		}
	}

	drawCodewords(words: number[]): void {
		const size = this.size;
		let i = 0;
		for (let right = size - 1; right >= 1; right -= 2) {
			if (right === 6) right = 5;
			const upward = ((right + 1) & 2) === 0;
			for (let step = 0; step < size; step += 1) {
				const y = upward ? size - 1 - step : step;
				for (let j = 0; j < 2; j += 1) {
					const x = right - j;
					if (this.reserved[y][x] || i >= words.length * 8) continue;
					this.modules[y][x] = ((words[i >>> 3] >>> (7 - (i & 7))) & 1) === 1;
					i += 1;
				}
			}
		}
	}

	#applyMask(mask: number): void {
		for (let y = 0; y < this.size; y += 1) {
			for (let x = 0; x < this.size; x += 1) {
				if (!this.reserved[y][x] && masked(mask, x, y)) this.modules[y][x] = !this.modules[y][x];
			}
		}
	}

	/** The mask with the lowest penalty, applied with its format bits. */
	chooseMask(): void {
		let best = 0;
		let lowest = Infinity;
		for (let mask = 0; mask < 8; mask += 1) {
			this.#applyMask(mask);
			this.#format(mask);
			const score = penalty(this.modules);
			if (score < lowest) {
				lowest = score;
				best = mask;
			}
			this.#applyMask(mask);
		}
		this.#applyMask(best);
		this.#format(best);
	}
}

const FINDER_LIKE = [
	[true, false, true, true, true, false, true, false, false, false, false],
	[false, false, false, false, true, false, true, true, true, false, true]
];

function linePenalty(line: boolean[]): number {
	let score = 0;
	let run = 1;
	for (let i = 1; i <= line.length; i += 1) {
		if (i < line.length && line[i] === line[i - 1]) {
			run += 1;
			continue;
		}
		if (run >= 5) score += run - 2;
		run = 1;
	}
	for (let i = 0; i + 11 <= line.length; i += 1) {
		for (const shape of FINDER_LIKE) {
			if (shape.every((dark, k) => line[i + k] === dark)) score += 40;
		}
	}
	return score;
}

/** The standard's four penalty rules; the lowest score is the easiest code to read. */
export function penalty(modules: QrMatrix): number {
	const size = modules.length;
	let score = 0;
	for (let i = 0; i < size; i += 1) {
		score += linePenalty(modules[i]);
		score += linePenalty(modules.map((row) => row[i]));
	}
	for (let y = 0; y + 1 < size; y += 1) {
		for (let x = 0; x + 1 < size; x += 1) {
			const c = modules[y][x];
			if (c === modules[y][x + 1] && c === modules[y + 1][x] && c === modules[y + 1][x + 1]) {
				score += 3;
			}
		}
	}
	const dark = modules.reduce((sum, row) => sum + row.filter(Boolean).length, 0);
	const total = size * size;
	score += (Math.ceil(Math.abs(dark * 20 - total * 10) / total) - 1) * 10;
	return score;
}
