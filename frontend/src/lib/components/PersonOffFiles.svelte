<script lang="ts">
	/*
	 * NOT ON THE GALLERY: a `ConfirmDialog` over a server count, which has its entry.
	 */
	/* The question before a person comes off a selection of files whose faces carry the name. */
	import { ConfirmDialog } from '$lib/components/common';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { shortName } from '$lib/entity/short-name';
	import { clearsNames, facesNamingIn, type NamingFaces } from '$lib/people/off-files';

	let open = $state(false);
	let person = $state('');
	/** The file by name where there is one, else how many. */
	let from = $state('');
	let several = $state(true);
	let asked = $state(0);
	let naming = $state<NamingFaces>({ faces: 0, files: [] });
	let answer: ((yes: boolean) => void) | null = null;

	function answered(yes: boolean): void {
		const waiting = answer;
		answer = null;
		waiting?.(yes);
	}

	/** Whether to go on: asked only where a face would lose the name. Throws if that is unread. */
	export async function ask(
		ids: readonly string[],
		who: { id: string; name: string },
		only: string | null
	): Promise<boolean> {
		const found = await facesNamingIn(ids, who.id);
		if (found.faces === 0) return true;
		answered(false);
		naming = found;
		person = who.name;
		asked = ids.length;
		several = asked > 1;
		from = several ? filesSaid(asked) : only ? shortName(only) : 'this file';
		open = true;
		return new Promise((settle) => (answer = settle));
	}

	/* Cancel, Escape and a file followed out of the list all shut it unanswered. */
	$effect(() => {
		if (!open) answered(false);
	});

	function followed(event: MouseEvent): void {
		if (event.target instanceof Element && event.target.closest('a')) open = false;
	}
</script>

<ConfirmDialog
	bind:open
	title="Remove {person} from {from}?"
	consequence={several
		? 'Nothing is deleted and the files stay where they are.'
		: 'Nothing is deleted and the file stays where it is.'}
	confirmLabel="Remove"
	onconfirm={() => answered(true)}
>
	{#snippet extra()}
		<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events:
			nothing here is operated; a link inside shuts the question it leaves. -->
		<div class="also" onclick={followed}>
			<HistorySentence
				pieces={[]}
				what={clearsNames(naming.faces, person, naming.files.length, asked)}
				detail={several
					? [{ kind: 'asset', words: filesSaid(naming.files.length), entries: naming.files }]
					: []}
			/>
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.also {
		margin-block-end: var(--space-5);
		font: var(--text-body);
		color: var(--sift-ink-2);
	}
</style>
