/* A task's card is its rows on Activity: the same record, and of a pass it shares its own part. */
import { expect, it } from 'vitest';
import { recordOf, standingOf } from './rows-of-task';
import { choreOf, held, pageOf, passOf, range, record } from './testing-records';

const part = (type: string, done: number, total: number, over = {}) => ({
	type,
	product: type,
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
	record: null,
	off: null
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

it('names a part by the row it has', () => {
	expect(standingOf(PRINT, prints({}))[0].title).toBe('Fingerprint');
});

it('leaves a part that only a press starts at rest with its files left, and off only by a switch', () => {
	const parts = [part('print', 1, 40), part('music', 0, 40, { on: false })];
	const page = prints({ state: 'working', left: { queued: 39 }, ends: range(60, 120) }, parts);
	expect(recordOf(MUSIC, page)).toMatchObject({
		...{ state: 'idle', done: 0, total: 40, ends: null },
		left: { queued: 0, coming: 0, on_request: 40 }
	});
	const switched = { ...MUSIC, off: { key: 'music.on', section: 'Music' } };
	expect(recordOf(switched, page)).toMatchObject({ state: 'off', total: 0 });
});

it('says Paused of a part that is', () => {
	const parts = [part('print', 1, 40, { paused: true }), part('music', 0, 40)];
	const page = prints({ state: 'idle' }, parts);
	expect(recordOf(PRINT, page)).toMatchObject({ state: 'held', held: { by: 'paused' } });
	const all = prints({ ...held('paused'), left: { queued: 1 } }, [
		part('print', 40, 40, { paused: true })
	]);
	expect(recordOf(PRINT, all)?.state, 'with nothing left of it too').toBe('held');
});

it("is at rest where no file wants its part, whatever the pass is doing for another's", () => {
	const parts = [part('print', 12, 40), part('music', 0, 0, { on: false })];
	const page = prints({ state: 'working', running: 2, left: { queued: 28 } }, parts);
	expect(recordOf(MUSIC, page)).toMatchObject({ state: 'idle', running: 0, done: 0, total: 0 });
	expect(recordOf(PRINT, page)?.state).toBe('working');
	const counting = parts.map((one) => ({ ...one, done: 0, total: 0 }));
	expect(recordOf(MUSIC, prints({ state: 'due' }, counting))?.state).toBe('due');
});

it('says what the pass says before its parts are counted', () => {
	const page = prints({ state: 'due', waiting: 3 }, []);
	expect(recordOf(PRINT, page)?.state).toBe('due');
});
