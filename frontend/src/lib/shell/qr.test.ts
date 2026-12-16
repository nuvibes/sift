import { describe, expect, it } from 'vitest';
import {
	formatBits,
	gfMultiply,
	penalty,
	qrMatrix,
	qrPath,
	qrPicture,
	qrSide,
	rsEcc,
	QUIET_ZONE
} from './qr';
import { DECODED } from './qr.fixtures';

const bits = (matrix: boolean[][]) => matrix.map((row) => row.map((d) => (d ? '1' : '0')).join(''));

describe('the QR encoder', () => {
	it('draws the same modules as codes a real reader decoded', () => {
		for (const { text, rows } of DECODED) expect(bits(qrMatrix(text))).toEqual(rows);
	});

	it('gives level M the format bits the standard tabulates', () => {
		const table = [
			'101010000010010',
			'101000100100101',
			'101111001111100',
			'101101101001011',
			'100010111111001',
			'100000011001110',
			'100111110010111',
			'100101010100000'
		];
		table.forEach((want, mask) =>
			expect(formatBits(mask).toString(2).padStart(15, '0')).toBe(want)
		);
	});

	it('makes the error correction of the standard worked example (1-M)', () => {
		const data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17];
		expect(rsEcc(data, 10)).toEqual([196, 35, 39, 119, 235, 215, 231, 226, 93, 23]);
		expect(gfMultiply(0x80, 2)).toBe(0x1d);
	});

	it('takes the smallest version that holds the text, up to the largest', () => {
		expect(qrMatrix('a').length).toBe(21);
		expect(qrMatrix('x'.repeat(14)).length).toBe(21);
		expect(qrMatrix('x'.repeat(15)).length).toBe(25);
		expect(qrMatrix('x'.repeat(2331)).length).toBe(177);
		expect(() => qrMatrix('x'.repeat(2332))).toThrow(RangeError);
	});

	it('writes the version information from version 7', () => {
		const matrix = qrMatrix('x'.repeat(110));
		expect(matrix.length).toBe(45);
		// Version 7 is 000111 110010 010100, its last bit at the top of the block.
		const block = [0, 1, 2, 3, 4, 5].map((b) => [0, 1, 2].map((a) => matrix[b][34 + a]));
		const read = block
			.flat()
			.map((d) => (d ? '1' : '0'))
			.reverse()
			.join('');
		expect(read).toBe('000111110010010100');
	});

	it('draws dark modules as runs, offset by the quiet zone', () => {
		const matrix = [
			[true, true, false],
			[false, false, true]
		];
		expect(qrPath(matrix)).toBe(
			`M${QUIET_ZONE} ${QUIET_ZONE}h2v1h-2zM${2 + QUIET_ZONE} ${1 + QUIET_ZONE}h1v1h-1z`
		);
		expect(qrSide(qrMatrix('a'))).toBe(21 + 2 * QUIET_ZONE);
	});

	it('draws a picture with no address of its own, black on white', () => {
		const svg = decodeURIComponent(qrPicture('a').replace('data:image/svg+xml,', ''));
		expect(svg).toContain(`viewBox="0 0 ${21 + 2 * QUIET_ZONE} ${21 + 2 * QUIET_ZONE}"`);
		expect(svg).toContain('fill="white"');
		expect(svg).toContain(`d="${qrPath(qrMatrix('a'))}" fill="black"`);
	});

	it('scores a long run, a block and a finder-like line', () => {
		const flat = Array.from({ length: 11 }, () => new Array<boolean>(11).fill(false));
		const striped = flat.map((row, y) => row.map((_, x) => (x + y) % 2 === 0));
		expect(penalty(flat)).toBeGreaterThan(penalty(striped));
	});
});
