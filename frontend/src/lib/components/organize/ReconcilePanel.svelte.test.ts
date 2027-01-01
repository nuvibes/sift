import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { Disagreement } from '$lib/entity/reconcile.svelte';

const mocks = vi.hoisted(() => ({
	disagreementsOf: vi.fn(),
	settle: vi.fn(),
	labels: [] as { subject: string; key: string; label: string }[]
}));

vi.mock('$lib/entity/reconcile.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/reconcile.svelte')>()),
	disagreementsOf: mocks.disagreementsOf,
	settle: mocks.settle
}));

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	class Standing extends real.Fields {
		override of(subject: string): never[] {
			return mocks.labels.filter((one) => one.subject === subject) as never[];
		}
	}
	return { ...real, fields: new Standing() };
});

import { answered } from '$lib/organize/organize.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import ReconcilePanel from './ReconcilePanel.svelte';

function row(over: Partial<Disagreement> = {}): Disagreement {
	return {
		subject: 'person',
		local_id: 'p-1',
		name: 'Jane',
		box_id: 'box-1',
		box_name: 'StashDB',
		key: 'birth_date',
		mine: '1990-01-01',
		theirs: '1991-02-02',
		mine_said: null,
		theirs_said: null,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.labels = [];
	mocks.disagreementsOf.mockResolvedValue([]);
	mocks.settle.mockResolvedValue({ files: 0, fields: 0, created: 0, decision_id: 'd-1' });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

async function draw(onchange?: (waiting: number) => void, onwritten?: () => void): Promise<void> {
	drawn = mount(ReconcilePanel, {
		target: host,
		props: { subject: 'person', localId: 'p-1', onchange, onwritten }
	}) as Record<string, unknown>;
	flushSync();
	await tick();
	await tick();
	flushSync();
}

function pressIn(field: string, label: string): void {
	const line = [...host.querySelectorAll('tbody tr')].find(
		(one) => one.querySelector('th')?.textContent?.trim() === field
	);
	const button = [...(line?.querySelectorAll('button') ?? [])].find(
		(one) => one.textContent?.trim() === label
	);
	if (!button) throw new Error(`no button reading "${label}" on "${field}"`);
	button.click();
	flushSync();
}

function press(label: string): void {
	const button = [...host.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === label
	);
	if (!button) throw new Error(`no button reading "${label}"`);
	button.click();
	flushSync();
}

it('draws both answers on the row, so the question can be read without opening anything', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);

	await draw();

	expect(host.textContent).toContain('1990-01-01');
	expect(host.textContent).toContain('1991-02-02');
	expect(host.textContent).toContain('StashDB');
});

it('puts the whole question on ONE row, so it reads at the height of a history row', async () => {
	mocks.labels = [{ subject: 'person', key: 'birth_date', label: 'Birthdate' }];
	mocks.disagreementsOf.mockResolvedValue([row()]);

	await draw();

	const rows = [...host.querySelectorAll('tbody tr')];
	expect(rows).toHaveLength(1);
	const only = rows[0];
	expect(only.textContent).toContain('Birthdate');
	expect(only.textContent).toContain('1990-01-01');
	expect(only.textContent).toContain('1991-02-02');
	expect(only.querySelectorAll('button')).toHaveLength(2);
	expect(only.querySelectorAll('ul, ol, table')).toHaveLength(0);
});

it('lines the same field up under the same heading on every row', async () => {
	mocks.labels = [{ subject: 'person', key: 'birth_date', label: 'Birthdate' }];
	mocks.disagreementsOf.mockResolvedValue([
		row(),
		row({ key: 'height_cm', mine: 170, theirs: 172 }),
		row({ box_id: 'box-2', box_name: 'Another box', key: 'eyes', mine: 'brown', theirs: 'blue' })
	]);

	await draw();

	const headings = [...host.querySelectorAll('thead th')].map((cell) => cell.textContent?.trim());
	expect(headings).toEqual(['Field', 'Stash-box', 'Yours', 'Theirs', '']);

	const rows = [...host.querySelectorAll('tbody tr')];
	expect(rows).toHaveLength(3);
	for (const one of rows) expect(one.querySelectorAll('th, td')).toHaveLength(headings.length);

	expect(host.querySelectorAll('tbody')[0].textContent).not.toContain('Yours');
});

it('calls a field what the record calls it, not what the column is called', async () => {
	mocks.labels = [{ subject: 'person', key: 'birth_date', label: 'Birthdate' }];
	mocks.disagreementsOf.mockResolvedValue([row()]);

	await draw();

	expect(host.textContent).toContain('Birthdate');
});

it('falls back to the key when this server has never described that field', async () => {
	mocks.disagreementsOf.mockResolvedValue([row({ key: 'invented_later' })]);

	await draw();

	expect(host.textContent).toContain('invented_later');
});

it('says a value nobody filled in, rather than leaving half the comparison blank', async () => {
	mocks.disagreementsOf.mockResolvedValue([row({ mine: null })]);

	await draw();

	expect(host.textContent).toContain('nothing');
});

it("draws a box's constant in the server's words, the ones its History line uses", async () => {
	mocks.disagreementsOf.mockResolvedValue([
		row({
			key: 'breast_type',
			mine: 'FAKE',
			theirs: 'NATURAL',
			mine_said: 'Fake',
			theirs_said: 'Natural'
		})
	]);

	await draw();

	const cells = [...host.querySelectorAll('td.value')].map((one) => one.textContent?.trim());
	expect(cells).toEqual(['Fake', 'Natural']);
});

it('reads a list as its entries rather than as a shape', async () => {
	mocks.disagreementsOf.mockResolvedValue([row({ theirs: ['Jane', 'JD'] })]);

	await draw();

	expect(host.textContent).toContain('Jane, JD');
});

it('sends the decision even when the answer is to keep what is already there', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	await draw();

	press('Keep yours');

	expect(mocks.settle).toHaveBeenCalledWith(expect.objectContaining({ key: 'birth_date' }), false);
});

it('sends the other answer when that is the one pressed', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	await draw();

	press('Use theirs');

	expect(mocks.settle).toHaveBeenCalledWith(expect.objectContaining({ key: 'birth_date' }), true);
});

it('reads the pile again once one has been settled', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	await draw();
	mocks.disagreementsOf.mockClear();

	press('Use theirs');
	await tick();
	await tick();

	expect(mocks.disagreementsOf).toHaveBeenCalled();
});

it('draws nothing at all when this record has no disagreement', async () => {
	await draw();

	expect(host.textContent?.trim()).toBe('');
});

it('says so when the pile could not be read', async () => {
	mocks.disagreementsOf.mockRejectedValue(new Error('offline'));

	await draw();

	expect(host.textContent).toContain("Sift couldn't save your answer. Try again.");
});

it('keeps the other rows on screen while it reloads after a decision', async () => {
	mocks.labels = [
		{ subject: 'person', key: 'birth_date', label: 'Born' },
		{ subject: 'person', key: 'height', label: 'Height' }
	];
	mocks.disagreementsOf.mockResolvedValue([row(), row({ key: 'height', mine: 160, theirs: 165 })]);
	await draw();
	expect(host.textContent).toContain('Born');

	mocks.disagreementsOf.mockReturnValue(new Promise(() => {}));
	pressIn('Born', 'Keep yours');
	await tick();
	flushSync();

	expect(host.textContent).not.toContain('Born');
	expect(host.textContent).toContain('Height');
	expect(host.querySelector('.bone')).toBeNull();
});

it('takes the row away THE MOMENT it is pressed, before the server has answered', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	const told: number[] = [];
	await draw((waiting) => told.push(waiting));
	mocks.settle.mockReturnValue(new Promise(() => {}));

	press('Use theirs');

	expect(host.querySelector('tbody tr')).toBeNull();
	expect(told.at(-1)).toBe(0);
});

it('lets the next row be pressed while the first is still on its way', async () => {
	mocks.disagreementsOf.mockResolvedValue([row(), row({ key: 'height', mine: 160, theirs: 165 })]);
	await draw();
	mocks.settle.mockReturnValue(new Promise(() => {}));

	press('Keep yours');
	press('Keep yours');

	expect(mocks.settle).toHaveBeenCalledTimes(2);
	expect(host.querySelector('tbody tr')).toBeNull();
});

it('puts the row back where it stood when the server refuses it, and says so', async () => {
	mocks.labels = [
		{ subject: 'person', key: 'birth_date', label: 'Born' },
		{ subject: 'person', key: 'height', label: 'Height' }
	];
	mocks.disagreementsOf.mockResolvedValue([row(), row({ key: 'height', mine: 160, theirs: 165 })]);
	await draw();
	let refuse: (error: Error) => void = () => {};
	mocks.settle.mockReturnValue(new Promise((_, no) => (refuse = no)));

	pressIn('Born', 'Use theirs');
	expect(host.textContent).not.toContain('Born');
	refuse(new Error('offline'));
	await tick();
	await tick();
	flushSync();

	const rows = [...host.querySelectorAll('tbody tr th')].map((one) => one.textContent?.trim());
	expect(rows).toEqual(['Born', 'Height']);
	expect(host.textContent).toContain("Sift couldn't save your answer. Try again.");
});

it('does not bring a pressed row back from a read that answers before its write lands', async () => {
	mocks.disagreementsOf.mockResolvedValue([row(), row({ key: 'height', mine: 160, theirs: 165 })]);
	await draw();
	mocks.settle.mockReturnValueOnce(new Promise(() => {}));
	mocks.disagreementsOf.mockResolvedValue([row({ key: 'height', mine: 160, theirs: 165 })]);

	pressIn('height', 'Keep yours');
	pressIn('birth_date', 'Keep yours');
	await tick();
	await tick();
	await tick();
	flushSync();

	expect(mocks.disagreementsOf).toHaveBeenCalledTimes(2);
	expect(host.querySelector('tbody tr')).toBeNull();
});

it('signs for the answer with the Undo toast and the decided signal, once the write has landed', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	await draw();
	const before = answered.stamp;
	let land: (value: unknown) => void = () => {};
	mocks.settle.mockReturnValue(new Promise((yes) => (land = yes)));

	press('Keep yours');
	expect(answered.stamp).toBe(before);

	land({ files: 0, fields: 0, created: 0, decision_id: 'd-1' });
	await tick();
	await tick();

	expect(answered.stamp).toBeGreaterThan(before);
	const toast = toasts.items.at(-1);
	expect(toast?.message).toBe(
		"Kept your birth_date for Jane: 1990-01-01, not StashDB's 1991-02-02"
	);
	expect(toast?.action?.label).toBe('Undo');
});

it("says what the receipt says, from the server's own sentence, set-aside boxes and all", async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	await draw();
	const receipt =
		"Used StashDB's birth_date for Jane: 1991-02-02, instead of 1990-01-01; FansDB's 1992-03-03 set aside";
	mocks.settle.mockResolvedValue({
		files: 0,
		fields: 1,
		created: 0,
		decision_id: 'd-3',
		said: receipt
	});

	press('Use theirs');
	await tick();
	await tick();

	expect(toasts.items.at(-1)?.message).toBe(receipt);
});

it('tells the page to read the record again when a press wrote a field onto it', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	const onwritten = vi.fn();
	await draw(undefined, onwritten);
	mocks.settle.mockResolvedValue({ files: 0, fields: 1, created: 0, decision_id: 'd-2' });

	press('Use theirs');
	await tick();
	await tick();

	expect(onwritten).toHaveBeenCalledTimes(1);
});

it('does not, when keeping yours wrote nothing', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);
	const onwritten = vi.fn();
	await draw(undefined, onwritten);

	press('Keep yours');
	await tick();
	await tick();

	expect(onwritten).not.toHaveBeenCalled();
});

it('draws nothing at all while it waits, because it draws nothing when there is nothing', async () => {
	let answer: (rows: Disagreement[]) => void = () => {};
	mocks.disagreementsOf.mockReturnValue(
		new Promise<Disagreement[]>((resolve) => {
			answer = resolve;
		})
	);

	await draw();

	expect(host.querySelector('.skeleton')).toBeNull();
	expect(host.textContent?.trim()).toBe('');

	answer([row()]);
	await tick();
	await tick();
	flushSync();

	expect(host.textContent).toContain('1990-01-01');
});

it('asks about THIS record and nothing else', async () => {
	mocks.disagreementsOf.mockResolvedValue([]);

	await draw();

	expect(mocks.disagreementsOf).toHaveBeenCalledWith('person', 'p-1');
});

it('but a real failure is still reported', async () => {
	mocks.disagreementsOf.mockRejectedValue(new Error('the database is gone'));

	await draw();

	expect(host.textContent).toContain("Sift couldn't save your answer. Try again.");
});

async function drawTelling(): Promise<ReturnType<typeof vi.fn>> {
	const told = vi.fn();
	drawn = mount(ReconcilePanel, {
		target: host,
		props: { subject: 'person', localId: 'p-1', onchange: told }
	}) as Record<string, unknown>;
	flushSync();
	await tick();
	await tick();
	flushSync();
	return told;
}

it('says how many are waiting when the read answers', async () => {
	mocks.disagreementsOf.mockResolvedValue([row()]);

	expect(await drawTelling()).toHaveBeenCalledWith(1, ['StashDB']);
});

it('says none are waiting when the read is refused, for the same reason', async () => {
	mocks.disagreementsOf.mockRejectedValue(new Error('the database is gone'));

	expect(await drawTelling()).toHaveBeenCalledWith(0, []);
});
