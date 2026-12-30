/* The Smart Search status line: described, not described, and the files not read yet. */

import { expect, it } from 'vitest';
import { semanticStatusLine } from './Semantic.search';

type Status = NonNullable<Parameters<typeof semanticStatusLine>[0]>;

function status(over: Partial<Status> = {}): Status {
	return {
		supported: true,
		enabled: true,
		ready: true,
		family: 'base',
		device: 'cpu',
		indexed_frames: 0,
		described_files: 0,
		counted: true,
		device_checking: false,
		waiting_files: 0,
		unread_files: 0,
		running_jobs: 0,
		problem: null,
		why: null,
		described_by_another_model: 0,
		installed: [],
		switch: null,
		...over
	};
}

it('says the files not read yet after the ones not described', () => {
	const line = semanticStatusLine(
		status({ described_files: 42423, waiting_files: 4, unread_files: 51793 }),
		true,
		'the GPU'
	);
	expect(line).toBe(
		`Ready. Running on the GPU. ${(42423).toLocaleString()} files described, 4 not described yet, and ${(51793).toLocaleString()} more waiting for the Scan task.`
	);
});

it('says what it said before when nothing is unread', () => {
	expect(
		semanticStatusLine(status({ described_files: 1, waiting_files: 0 }), true, 'the CPU')
	).toBe('Ready. Running on the CPU. 1 file described, 0 not described yet.');
});

it('says it is counting, never a figure of nothing, before the first count', () => {
	expect(semanticStatusLine(status({ counted: false }), true, 'the CPU')).toBe(
		'Ready. Running on the CPU. Calculating: counting the files in your library.'
	);
});

it('says it is still checking the device, never that it is ready on one', () => {
	expect(semanticStatusLine(status({ device_checking: true }), true, 'the CPU')).toMatch(
		/^Sift is still checking whether the models run on the GPU or the CPU. /
	);
});

it('says the running count while the library is counted', () => {
	expect(
		semanticStatusLine(status({ counted: false }), true, 'the CPU', { done: 2, left: 5 })
	).toBe('Ready. Running on the CPU. 2 files described, 5 not described yet.');
});
