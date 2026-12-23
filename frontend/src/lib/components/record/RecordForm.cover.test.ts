/* Lists that arrive as records of their own are saved as the words in them. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import RecordForm from './RecordForm.svelte';

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	const field = (key: string, kind: string) => ({
		key,
		label: key,
		kind,
		editable: true,
		help: null
	});
	class Standing extends real.Fields {
		override of(): never[] {
			return [
				field('aliases', 'names'),
				field('links', 'links'),
				field('notes', 'text')
			] as never[];
		}
	}
	return { ...real, fields: new Standing() };
});
/* Each field's own editor has tests of its own; what the form makes of a draft is this one's. */
vi.mock('./FieldEditor.svelte', () => ({ default: () => ({}) }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('sends the words of each entry, trimmed, and leaves the blank ones out', async () => {
	const onsave = vi.fn(async () => {});
	drawn = mount(RecordForm, {
		target: document.body,
		props: {
			subject: 'person',
			label: 'record',
			oncancel: () => {},
			onsave,
			values: {
				aliases: [{ alias: ' quillmoss ' }, { name: 'reed' }, ' ', 7],
				links: [{ url: 'https://example.com/a', alias: 'no' }],
				notes: ' as typed '
			}
		}
	}) as Record<string, unknown>;
	flushSync();

	document
		.querySelector('form')!
		.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	for (let turn = 0; turn < 6; turn += 1) await tick();

	expect(onsave.mock.calls).toEqual([
		[{ aliases: ['quillmoss', 'reed', '7'], links: ['https://example.com/a'], notes: ' as typed ' }]
	]);
});
