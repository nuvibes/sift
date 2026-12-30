/** What the one-press-height gate refuses, driven with lines written for the purpose.
 *
 * `scripts/check_press_height.js` holds every press to `--control-height`, and the small height to
 * the holders that are themselves small.
 */

import { describe, expect, it } from 'vitest';

import { KEPT, pressHeightFaultsIn } from '../../../scripts/lib/press-height.js';

const A_SCREEN = 'lib/components/entity/EntityCard.svelte';
const A_PANE = 'lib/settings-ui/Profile.svelte';
const faults = (code: string, where = A_SCREEN) =>
	pressHeightFaultsIn(code, where).map((one: { what: string }) => one.what);

describe('the one-press-height gate', () => {
	it.each([
		['a small Button', '<Button size="small" onclick={go}>Go</Button>'],
		['a size worked out', "<Button size={big ? 'medium' : 'small'} icon=\"add\" />"],
		['a small half of a split', '<SplitButton size="small" trailingLabel="More">Run</SplitButton>'],
		['a small file chooser', '<ChooseFile size="small" label="Pick">Choose</ChooseFile>'],
		['a size after a handler', '<Button onclick={() => go(1)} size="medium">Go</Button>']
	])('refuses %s', (_name, code) => {
		expect(faults(code)).toEqual([expect.stringContaining('a size handed to')]);
	});

	it('refuses the small height given by a holder that is not kept small', () => {
		expect(faults('<PressSize size="small">{@render children()}</PressSize>')).toEqual([
			expect.stringContaining('not kept small')
		]);
		expect(faults("givePressSize('small');")).toEqual([expect.stringContaining('not kept small')]);
	});

	it('refuses the small token outside a kept holder', () => {
		expect(faults('.mark { block-size: var(--control-height-sm); }')).toEqual([
			expect.stringContaining('`--control-height-sm`')
		]);
	});

	it('lets each kept holder give the small height and lay its tracks from it', () => {
		for (const where of Object.keys(KEPT)) {
			const code =
				'<PressSize size="small">{@render actions()}</PressSize>\n' +
				'.actions { inline-size: calc(2 * var(--control-height-sm)); }';
			expect(faults(code, where), where).toEqual([]);
		}
	});

	it('lets the button itself read the small token, and nobody else', () => {
		const rule = '.small { min-block-size: var(--control-height-sm); }';
		expect(faults(rule, 'lib/components/common/Button.svelte')).toEqual([]);
		expect(faults(rule, 'lib/components/common/Chip.svelte')).toHaveLength(1);
	});

	it("refuses a link as a settings row's press, in the row or handed to it", () => {
		const inRow =
			'<LabelledRow label="Scan">\n\t<Button tone="link" onclick={edit}>Edit</Button>\n</LabelledRow>';
		const handed =
			'{#snippet act()}\n\t<Button tone="link" onclick={undo}>Undo</Button>\n{/snippet}';
		expect(faults(inRow, A_PANE)).toEqual([expect.stringContaining('a link as a settings row')]);
		expect(faults(handed, A_PANE)).toEqual([expect.stringContaining('a link as a settings row')]);
	});

	it("refuses a filled settings row press that is not a typed form's Save", () => {
		const rename =
			'<FieldRow label="Name">\n\t{#snippet press()}\n\t\t<Button type="submit" tone="primary" icon="edit_square">Rename</Button>\n\t{/snippet}\n</FieldRow>';
		expect(faults(rename, A_PANE)).toEqual([expect.stringContaining('a filled press')]);
		const add =
			'<ActionRow label="Boxes">\n\t<Button tone="primary" icon="add" onclick={add}>Add</Button>\n</ActionRow>';
		expect(faults(add, A_PANE)).toEqual([expect.stringContaining('a filled press')]);
	});

	it("passes a typed form's Save, a plain row press and a dialog opened from a row", () => {
		const legal =
			'<FieldRow label="Password">\n\t{#snippet press()}\n\t\t<Button type="submit" tone="primary" icon="save">Save</Button>\n\t{/snippet}\n</FieldRow>\n' +
			'<LabelledRow label="Device id">\n\t<Button icon="content_copy" onclick={copy}>Copy</Button>\n' +
			'\t<Modal open title="Sure?">\n\t\t<Button tone="primary" onclick={go}>Delete</Button>\n\t</Modal>\n</LabelledRow>';
		expect(faults(legal, A_PANE)).toEqual([]);
	});

	it('leaves a link inside a sentence on a pane, and any tone off the panes, alone', () => {
		const sentence = '<p>2 failed. <Button tone="link" onclick={retry}>Try again</Button></p>';
		expect(faults(sentence, A_PANE)).toEqual([]);
		const card = '<LabelledRow label="A">\n\t<Button tone="primary">Go</Button>\n</LabelledRow>';
		expect(faults(card, A_SCREEN)).toEqual([]);
	});

	it('names a kept holder for each place the small press is kept', () => {
		expect(Object.values(KEPT)).toEqual(
			expect.arrayContaining([
				'a Notice',
				'a toast',
				"a row of the tasks' table",
				'a row of Downloads',
				"the mini player's bar"
			])
		);
	});
});
