/** What the message-length gate refuses, driven with components written for the purpose.
 *
 * `scripts/check_message_length.js` holds a confirm, a dialog's lead, an empty state and a notice
 * to three sentences outside "More about this".
 */

import { describe, expect, it } from 'vitest';

import { messagesIn, verdict } from '../../../scripts/lib/messages.js';

/* Tighter than the shipped limits, so the specimens stay short. */
const LIMITS = { sentences: 2, sentence_words: 25 };

const judged = (source: string, assembled: Record<string, string> = {}) =>
	messagesIn(source, 'C:/x/lib/X.svelte').map(
		(message: Parameters<typeof verdict>[0]) =>
			verdict(message, `lib/X.svelte  ${message.where}`, assembled, LIMITS).is
	);

const THREE = 'The files go. Their tags go with them. A later scan imports them as new.';

describe('the message-length gate', () => {
	it('refuses a three-sentence confirm', () => {
		expect(judged(`<ConfirmDialog consequence="${THREE}" confirmLabel="Delete" />`)).toEqual([
			'over'
		]);
	});

	it('passes the same words with the third sentence under More about this', () => {
		expect(
			judged(
				`<ConfirmDialog consequence="The files go. Their tags go with them." more="A later scan imports them as new." confirmLabel="Delete" />`
			)
		).toEqual(['ok']);
		expect(
			judged(`<ConfirmDialog consequence="The files go. Their tags go with them." confirmLabel="Delete">
	{#snippet extra()}<MoreAbout text="A later scan imports them as new." />{/snippet}
</ConfirmDialog>`)
		).toEqual(['ok']);
	});

	it('joins a message the way the screen does: a copy table, a ternary, a template', () => {
		const source = `<script lang="ts">
	const COPY = { gone: (n: number) => \`\${n} files go. \${n === 1 ? 'Its tags go' : 'Their tags go'} with them.\` };
	const said = $derived(COPY.gone(count) + ' A later scan imports them as new.');
</script>
<ConfirmDialog consequence={said} confirmLabel="Delete" />
<Empty scope="block">Nothing here. <strong>Add a folder</strong> to start. It takes a minute.</Empty>`;
		expect(judged(source)).toEqual(['over', 'over']);
	});

	it('counts a sentence per block, and leaves a control and a fold out', () => {
		const source = `<Note><p>Sift is restarting</p><p>It takes a few seconds</p><Button>Open the log now please</Button><MoreAbout text="${THREE}" /></Note>`;
		expect(judged(source)).toEqual(['ok']);
	});

	it("reads a confirm's extra steadily: what shows only on one branch is not part of its lead", () => {
		const extra = (inside: string) =>
			judged(`<ConfirmDialog consequence="The files go. Their tags go with them." confirmLabel="Delete">
	{#snippet extra()}${inside}{/snippet}
</ConfirmDialog>`);
		expect(extra('{#if busy}<p>Sift is deleting them now.</p>{/if}')).toEqual(['ok']);
		expect(extra('<p>A later scan imports them as new.</p>')).toEqual(['over']);
	});

	it('follows a name to its own function first, and a call to the object it returns', () => {
		const source = `<script lang="ts">
	const said = 'Outside. Not this. Nor this.';
	function ask(n: number) {
		const said = n === 1 ? 'The file goes.' : 'The files go.';
		return { consequence: \`\${said} Their tags go with them.\` };
	}
	const question = $derived(open ? ask(count) : null);
</script>
<ConfirmDialog consequence={question.consequence} confirmLabel="Delete" />`;
		expect(judged(source)).toEqual(['ok']);
	});

	it('refuses a sentence handed in whole, unless it is named with why', () => {
		const source = `<script lang="ts">let { detail } = $props();</script>
<ConfirmDialog consequence={\`The entries go. \${detail}\`} confirmLabel="Delete" />`;
		expect(judged(source)).toEqual(['unread']);
		expect(
			judged(source, {
				'lib/X.svelte  ConfirmDialog consequence={`The entries go. ${detail}`}':
					'the caller says it'
			})
		).toEqual(['allowed']);
	});

	it("leaves a failure line's handed-in sentence to the server's gate, and judges what is written", () => {
		const source = `<script lang="ts">
	let problem = $state('');
	problem = error.detail;
</script>
<Problem message={problem} />
<Problem message="${THREE}" />`;
		expect(judged(source)).toEqual(['handed-in', 'over']);
	});
});
