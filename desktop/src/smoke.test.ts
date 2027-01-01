import { describe, expect, it } from 'vitest';

import { answerSmokeRun, SMOKE_MARKER } from './smoke';

describe('a smoke run', () => {
	it('writes the marker, stops the process, and tells the caller it is over', () => {
		const said: string[] = [];
		const stopped: number[] = [];

		const answered = answerSmokeRun(
			['Sift.exe', '--smoke'],
			(line) => said.push(line),
			(code) => stopped.push(code)
		);

		expect(answered).toBe(true);
		expect(said).toEqual([`${SMOKE_MARKER}\n`]);
		expect(stopped).toEqual([0]);
	});

	it('says it started BEFORE it stops, which is the whole order', () => {
		const order: string[] = [];

		answerSmokeRun(
			['--smoke'],
			() => order.push('said'),
			() => order.push('stopped')
		);

		expect(order).toEqual(['said', 'stopped']);
	});

	it('does nothing at all to an ordinary launch', () => {
		const written: string[] = [];

		const stopped: number[] = [];
		const answered = answerSmokeRun(
			['Sift.exe'],
			(line) => written.push(line),
			(code) => stopped.push(code)
		);

		expect(answered).toBe(false);
		expect(written).toEqual([]);
		expect(stopped).toEqual([]);
	});

	it('is not answered by an argument that merely contains the word', () => {
		const written: string[] = [];

		const answered = answerSmokeRun(
			['Sift.exe', '--smoke-test', 'C:/--smoke/x.mp4'],
			(line) => written.push(line),
			() => written.push('stopped')
		);

		expect(answered).toBe(false);
		expect(written).toEqual([]);
	});

	it('ends the marker with a newline, which is what makes it findable in a stream', () => {
		const written: string[] = [];

		answerSmokeRun(
			['--smoke'],
			(line) => written.push(line),
			() => undefined
		);

		expect(written[0]?.endsWith('\n')).toBe(true);
		expect(written[0]?.trim()).toBe(SMOKE_MARKER);
	});
});
