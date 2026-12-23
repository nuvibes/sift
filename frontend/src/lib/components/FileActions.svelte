<script lang="ts" module>
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';

	type Options = components['schemas']['OrganizeOptions'];

	/** The one read the rows need, and the file it was asked about. */
	export type OrganizeAsk = { id: string; read: Promise<Options | null> };

	/** Asked by whoever begins reading the file, so the rows' answer comes with the file's own. */
	export function askOrganize(assetId: string): OrganizeAsk {
		const read = (async () => {
			try {
				return await api.get<Options>(`/assets/${assetId}/organize`);
			} catch {
				// Not on offer; nothing was asked yet, so no error.
				return null;
			}
		})();
		return { id: assetId, read };
	}
</script>

<script lang="ts">
	/*
	 * Renaming a file and putting a move back, where ONE file is looked at: the server is asked
	 * whether this file can be organized, and the rows are absent unless it can. The server refuses
	 * either way.
	 */
	import { untrack, type Snippet } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import { libraryChanges, WalkingPace, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { Button, Field, Modal, TextInput, Hint } from '$lib/components/common';
	import CopiesChoice from '$lib/components/CopiesChoice.svelte';
	import { partsOf } from '$lib/organize/copies';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		id: string;
		filename: string | null;
		/** The name is on the caller's screen, so it is told. */
		onrenamed?: (filename: string | null) => void;
		held?: boolean;
		/** The answer already asked for, by whoever began reading this file, so it is not asked twice. */
		first?: OrganizeAsk | null;
		/**
		 * `undo` is null until there is a move to put back, so the row is absent rather than
		 * greyed.
		 */
		children: Snippet<
			[
				{
					canOrganize: boolean;
					rename: () => void;
					undo: (() => void) | null;
					/** What the undo row says: which act it takes back. */
					undoLabel: string;
				}
			]
		>;
	}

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
	/* One undo takes back the last act, and says which act that was. */
	const undoLabel = $derived(options?.undo_kind === 'rename' ? 'Undo rename' : 'Undo move');

	/* A file stored in more than one place is renamed one copy at a time: the copies that can be. */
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
	/* What the file is called now, as the copy chosen is stored. */
	const named = $derived(copyName(copy) ?? name);

	/* Choosing another copy offers its own name, unless somebody has typed one already. */
	function chooseCopy(next: string | null) {
		if (typed === (named ?? '')) typed = copyName(next) ?? typed;
		copy = next;
	}

	$effect(() => {
		// A different asset's answer must not show while the new one is fetched.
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
	/* Asked again on the library bell, at a walking pace. */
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

	/* The server's sentence, as written: it says what to change. */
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
			// The box shuts with the file it was opened on.
			if (wanted === id) error = why;
			else toasts.show(why, { tone: 'error' });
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
			await ask(wanted);
		} catch (failure) {
			toasts.show(refusal(failure, "Sift couldn't undo your last change to this file"), {
				tone: 'error'
			});
		} finally {
			busy = false;
		}
	}
</script>

{@render children({
	canOrganize: allowed,
	rename: openRename,
	/* Only after a move, and only while the server still holds the record of one. Null rather than a
	   function that would do nothing, so the row can be left out entirely. */
	undo: allowed && options?.undo_move_id ? () => void undo() : null,
	undoLabel
})}

<!-- A sheet, since the row that opens it is in a menu at the top. -->
<Modal
	bind:open={renaming}
	title={named ? `Rename "${named}"` : 'Rename 1 file'}
	description="Give the file a new name on your disk. The file stays in the same folder."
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
	/* The copy, when there is one to choose, above the name it takes. */
	.naming {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
</style>
