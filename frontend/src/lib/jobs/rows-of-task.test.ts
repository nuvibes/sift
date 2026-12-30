/* A task's card is its rows on Activity: the same record, and of a pass it shares its own part. */
import { expect, it } from 'vitest';
import { recordOf, standingOf } from './rows-of-task';
import { choreOf, held, pageOf, passOf, range, record } from './testing-records';

const part = (type: string, done: number, total: number, over = {}) => ({
	type,
	caption: `files of ${type}`,
	done,
	total,
	on: true,
	paused: false,
	...over
});

const task = (rows: { key: string; parts: string[] }[]) => ({
	id: 't',
	title: 'T',
	rows,
	record: null
});
const prints = (
	over: Parameters<typeof record>[0],
	parts = [part('print', 40, 40), part('music', 5, 40)]
) => pageOf({ fingerprint: passOf('Fingerprint', record(over), { parts }) });
const PRINT = task([{ key: 'fingerprint', parts: ['print'] }]);
const MUSIC = task([{ key: 'fingerprint', parts: ['music'] }]);

it('hands over the very record a row is drawn from', () => {
	const [pass, chore] = [record({ state: 'working' }), record({ state: 'due', waiting: 2 })];
	const page = pageOf({ scan: passOf('Scan', pass) }, [choreOf('backup_run', 'Backups', chore)]);
	expect(standingOf(task([{ key: 'scan', parts: [] }]), page)[0].record).toBe(pass);
	expect(recordOf(task([{ key: 'backup_run', parts: [] }]), page)).toBe(chore);
	expect(recordOf(task([{ key: 'scan', parts: [] }]), null), 'before the page is read').toBeNull();
	const own = record({ state: 'later' });
	expect(recordOf({ ...task([]), record: own }, null)).toBe(own);
});

it("says of a shared pass only what is the task's own part of it", () => {
	const page = prints({ state: 'working', left: { queued: 35 }, ends: range(60, 120) });
	expect(recordOf(PRINT, page)).toMatchObject({ state: 'idle', done: 40, total: 40, ends: null });
	expect(recordOf(MUSIC, page)).toMatchObject({
		state: 'working',
		done: 5,
		total: 40,
		left: { queued: 35 },
		ends: range(60, 120)
	});
});

it("names a part as Activity's line for it, or as its row where the row draws no lines", () => {
	const named = (parts: ReturnType<typeof part>[]) => standingOf(PRINT, prints({}, parts))[0].title;
	expect(named([part('print', 40, 40), part('music', 5, 40)])).toBe('Files of print');
	expect(named([part('print', 40, 40), part('music', 0, 0)])).toBe('Fingerprint');
});

it('says Paused of a part that is, and Turned off of one that is', () => {
	const parts = [part('print', 1, 40, { paused: true }), part('music', 0, 40, { on: false })];
	const page = prints({ state: 'idle' }, parts);
	expect(recordOf(PRINT, page)).toMatchObject({ state: 'held', held: { by: 'paused' } });
	expect(recordOf(MUSIC, page)?.state).toBe('off');
	const all = prints({ ...held('paused'), left: { queued: 1 } }, [
		part('print', 40, 40, { paused: true })
	]);
	expect(recordOf(PRINT, all)?.state, 'with nothing left of it too').toBe('held');
});

it('says what the pass says before its parts are counted', () => {
	const page = prints({ state: 'due', waiting: 3 }, []);
	expect(recordOf(PRINT, page)?.state).toBe('due');
});
