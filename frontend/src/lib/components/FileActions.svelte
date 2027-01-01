<script lang="ts">
	import { untrack, type Snippet } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { libraryChanges, WalkingPace, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import CopiesChoice from '$lib/components/CopiesChoice.svelte';
	import { askOrganize, partsOf, type OrganizeAsk } from '$lib/organize/copies';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		id: string;
		filename: string | null;
		onrenamed?: (filename: string | null) => void;
		held?: boolean;
		first?: OrganizeAsk | null;
		children: Snippet<
			[
				{
					canOrganize: boolean;
					rename: () => void;
					undo: (() => void) | null;
					undoLabel: string;
				}
			]
		>;
	}

	type Options = components['schemas']['OrganizeOptions'];
	type Organized = components['schemas']['OrganizeDone'];

	let { id, filename, onrenamed, held = false, first = null, children }: Props = $props();

	let options = $state<Options | null>(null);
	let renaming = $state(false);
	let typed = $state('');
	let error = $state<string | undefined>(undefined);
	let busy = $state(false);
	let shownName = $state<string | null>(null);

	const name = $derived(shownName ?? filename);
	const allowed = $derived(options?.can_organize === true);
	const undoLabel = $derived(options?.undo_kind === 'rename' ? 'Undo rename' : 'Undo move');

	const renamable = $derived(
		(options?.copies ?? []).length > 1
			? (options?.copies ?? []).filter((one) => one.reason === null)
			: []
	);
	let copy = $state<string | null>(null);
	const copyName = (locationId: string | null) => {
		const chosen = renamable.find((one) => one.location_id === locationId);
		return chosen ? partsOf(chosen.path).name : null;
	};
	const named = $derived(copyName(copy) ?? name);

	function chooseCopy(next: string | null) {
		if (typed === (named ?? '')) typed = copyName(next) ?? typed;
		copy = next;
	}

	$effect(() => {
		options = null;
		shownName = null;
		renaming = false;
		if (held) return;
		const wanted = id;
		const begun = untrack(() => first);
		void (begun?.id === wanted ? begun : askOrganize(wanted)).read.then((answer) => {
			if (wanted === id) options = answer;
		});
	});
	whenChanged(libraryChanges, new WalkingPace(() => ask(id)));

	async function ask(assetId: string) {
		const answer = await askOrganize(assetId).read;
		if (assetId === id) options = answer;
	}

	function openRename() {
		copy = renamable[0]?.location_id ?? null;
		typed = named ?? '';
		error = undefined;
		renaming = true;
	}

	function refusal(failure: unknown, fallback: string): string {
		return failure instanceof ApiError && failure.detail ? failure.detail : fallback;
	}

	async function rename() {
		const wanted = id;
		busy = true;
		error = undefined;
		try {
			const done = await api.post<Organized>(`/assets/${wanted}/rename`, {
				body: copy === null ? { name: typed } : { name: typed, location_id: copy }
			});
			if (wanted !== id) return;
			shownName = done.filename;
			options = options && { ...options, undo_move_id: done.move_id, undo_kind: 'rename' };
			renaming = false;
			onrenamed?.(done.filename);
		} catch (failure) {
			const why = refusal(failure, "Sift couldn't rename the file.");
			if (wanted === id) error = why;
			else toasts.show(why, { tone: 'error', failure });
		} finally {
			busy = false;
		}
	}

	async function undo() {
		const moveId = options?.undo_move_id;
		if (!moveId) return;
		const wanted = id;
		busy = true;
		try {
			const done = await api.post<Organized>(`/moves/${moveId}/undo`, {});
			if (wanted !== id) return;
			shownName = done.filename;
			onrenamed?.(done.filename);
			if (done.said) toasts.show(done.said);
			await ask(wanted);
		} catch (failure) {
			toasts.show(refusal(failure, "Sift couldn't undo your last change to this file"), {
				tone: 'error',
				failure
			});
		} finally {
			busy = false;
		}
	}
</script>

{@render children({
	canOrganize: allowed,
	rename: openRename,
	undo: allowed && options?.undo_move_id ? () => void undo() : null,
	undoLabel
})}

<Modal
	bind:open={renaming}
	title={named ? `Rename "${named}"` : 'Rename 1 file'}
	description="Change the filename on your disk. The file stays in the same folder."
>
	<form
		class="naming"
		id="rename-file"
		onsubmit={(event) => {
			event.preventDefault();
			void rename();
		}}
	>
		<CopiesChoice
			copies={renamable}
			bind:value={() => copy, chooseCopy}
			label="Which copy to rename"
		/>
		<Field label="Name" {error}>
			{#snippet control({ id: fieldId, describedBy, invalid })}
				<!-- svelte-ignore a11y_autofocus: the sheet exists to be typed into -->
				<TextInput
					id={fieldId}
					bind:value={typed}
					{describedBy}
					{invalid}
					disabled={momentary(busy)}
					spellcheck="false"
					autocomplete="off"
					autofocus
				/>
			{/snippet}
		</Field>
	</form>

	{#snippet footer()}
		<div class="buttons">
			<Button type="button" onclick={() => (renaming = false)} disabled={momentary(busy)}>
				Cancel
			</Button>
			<Hint onlyWhy heading="Save" sentence={typed.trim() ? '' : GREYED.noName}>
				<Button
					type="submit"
					form="rename-file"
					tone="primary"
					icon="save"
					disabled={busy || !typed.trim()}
				>
					Save
				</Button>
			</Hint>
		</div>
	{/snippet}
</Modal>

<style>
	.naming {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
</style>
